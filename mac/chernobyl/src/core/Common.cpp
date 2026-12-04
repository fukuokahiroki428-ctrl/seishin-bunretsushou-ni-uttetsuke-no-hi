#include "Common.h"
#include <atomic>
#include <iterator>
#include <QReadWriteLock>
#ifndef Q_OS_WIN
#include <csignal>
#include <sys/types.h>
#endif
#include <QHash>
#include <QLockFile>
#include <QProcess>
#include <QUrl>
#include <QCryptographicHash>
#include <QSettings>
#include <QProcessEnvironment>
#include <QTimeZone>
#include <QLocale>
#include <QFile>
#include <QDir>
#ifdef Q_OS_MACOS
#include <sys/param.h>
#include <sys/mount.h>
#endif
#include <QDirIterator>
#include <QJsonObject>
#include <QJsonDocument>
#include <QMutex>
#include <QDateTime>
#include <QStorageInfo>
#include <QDebug>
#include <QRegularExpression>
#include <QCoreApplication>
#include <QFileInfo>
#include <QAtomicInt>
#include <QSaveFile>
#include <QStandardPaths>
#include <QTimer>
#include <QThread>
#include <QMutex>
#include <QRegularExpression>
#include <QJsonDocument>
#include <QJsonArray>
#include <QImage>
#include <QImageReader>
#include <QSet>
#include <QVarLengthArray>
#include <QTemporaryFile>
#include <QTextStream>
#include <QStringConverter>

#ifdef Q_OS_WIN
#include <sys/types.h>
#include <sys/utime.h>
#include <windows.h>
#else
#include <sys/stat.h>
#include <utime.h>
#include <cstring>
#ifdef Q_OS_MACOS
#include <sys/attr.h>
#include <unistd.h>
#include <time.h>
#endif
#endif

namespace Common {

static const QStringList weekdays = {
    "月曜日", "火曜日", "水曜日", "木曜日", "金曜日", "土曜日", "日曜日"
};

// English locale for parsing Twitter/Bluesky date strings (Mon, Jan, etc.)
static QLocale enLocale(QLocale::English, QLocale::UnitedStates);

QDateTime jstTime(const QDateTime &dt)
{
    static const QTimeZone jst = QTimeZone::fromSecondsAheadOfUtc(9 * 3600);
    return dt.toTimeZone(jst);
}

QDateTime jstNow() { return jstTime(QDateTime::currentDateTimeUtc()); }

QString jstText(const QString &raw, const QString &format)
{
    if (raw.isEmpty()) return raw;
    const QDateTime dt = parseISODate(raw);
    return dt.isValid() ? jstTime(dt).toString(format) : raw;
}

QDate jstToday() { return jstNow().date(); }

QString formatDateJapanese(const QDateTime &dt)
{
    if (!dt.isValid()) return QString();

    QDateTime dtLocal = dt.toUTC().addSecs(9 * 3600);  // UTC+9 (JST)

    int dow = dtLocal.date().dayOfWeek() - 1; // Qt: 1=Mon..7=Sun
    if (dow < 0 || dow > 6) dow = 0;

    return QString("%1年%2月%3日 %4 %5")
        .arg(dtLocal.date().year())
        .arg(dtLocal.date().month())
        .arg(dtLocal.date().day())
        .arg(weekdays[dow])
        .arg(dtLocal.time().toString("HH:mm:ss"));
}

QString formatDateJapanese(const QString &dateStr)
{
    QDateTime dt = parseISODate(dateStr);
    if (!dt.isValid()) return dateStr;
    return formatDateJapanese(dt);
}

// Month name lookup for manual Twitter date parsing
static const QMap<QString, int> monthMap = {
    {"Jan",1},{"Feb",2},{"Mar",3},{"Apr",4},{"May",5},{"Jun",6},
    {"Jul",7},{"Aug",8},{"Sep",9},{"Oct",10},{"Nov",11},{"Dec",12}
};

QDateTime parseISODate(const QString &dateStr)
{
    // Try various formats
    QDateTime dt;

    // ISO 8601 (Discord, Bluesky, etc.)
    dt = QDateTime::fromString(dateStr, Qt::ISODateWithMs);
    if (dt.isValid()) return dt;

    dt = QDateTime::fromString(dateStr, Qt::ISODate);
    if (dt.isValid()) return dt;

    // Twitter format: "Wed Oct 10 20:19:24 +0000 2018"
    // Manual parsing — QLocale::toDateTime can be unreliable across Qt versions/locales
    {
        QStringList parts = dateStr.split(' ', Qt::SkipEmptyParts);
        // Expected: [Wed, Oct, 10, 20:19:24, +0000, 2018]
        if (parts.size() == 6 && parts[4].startsWith('+') && monthMap.contains(parts[1])) {
            int month = monthMap[parts[1]];
            int day = parts[2].toInt();
            int year = parts[5].toInt();
            QStringList timeParts = parts[3].split(':');
            if (timeParts.size() == 3 && year > 2000 && day > 0 && day <= 31) {
                int hour = timeParts[0].toInt();
                int min = timeParts[1].toInt();
                int sec = timeParts[2].toInt();
                QDate d(year, month, day);
                QTime t(hour, min, sec);
                if (d.isValid() && t.isValid()) {
                    dt = QDateTime(d, t, QTimeZone::utc());
                    return dt;
                }
            }
        }
    }

    // Fallback: QLocale-based parsing
    dt = enLocale.toDateTime(dateStr, "ddd MMM dd HH:mm:ss +0000 yyyy");
    if (dt.isValid()) {
        dt.setTimeZone(QTimeZone::utc());
        return dt;
    }

    dt = enLocale.toDateTime(dateStr, "ddd MMM  d HH:mm:ss +0000 yyyy");
    if (dt.isValid()) {
        dt.setTimeZone(QTimeZone::utc());
        return dt;
    }

    // "yyyy-MM-dd HH:mm:ss"
    dt = QDateTime::fromString(dateStr, "yyyy-MM-dd HH:mm:ss");
    if (dt.isValid()) return dt;

    // "yyyy/MM/dd HH:mm"
    dt = QDateTime::fromString(dateStr, "yyyy/MM/dd HH:mm");
    if (dt.isValid()) return dt;

    qWarning() << "[Common] parseISODate failed for:" << dateStr;
    return QDateTime();
}

void setFileTimes(const QString &filePath, const QDateTime &timestamp)
{
    if (!timestamp.isValid()) {
        qWarning() << "[setFileTimes] Invalid timestamp for:" << filePath;
        return;
    }

    // utime uses UTC epoch
    qint64 epoch = timestamp.toSecsSinceEpoch();

#ifdef Q_OS_WIN
    // Windows: _wutime for Unicode path support
    struct _utimbuf times;
    times.actime = static_cast<time_t>(epoch);
    times.modtime = static_cast<time_t>(epoch);
    int ret = _wutime(filePath.toStdWString().c_str(), &times);
    if (ret != 0) {
        qWarning() << "[setFileTimes] _wutime failed for:" << filePath;
    }

    // Also set creation time via SetFileTime API
    HANDLE hFile = CreateFileW(filePath.toStdWString().c_str(),
        FILE_WRITE_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE,
        nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (hFile != INVALID_HANDLE_VALUE) {
        FILETIME ft;
        ULARGE_INTEGER uli;
        // Convert Unix epoch to Windows FILETIME (100ns intervals since 1601-01-01)
        uli.QuadPart = (epoch + 11644473600LL) * 10000000LL;
        ft.dwLowDateTime = uli.LowPart;
        ft.dwHighDateTime = uli.HighPart;
        SetFileTime(hFile, &ft, nullptr, &ft);  // creation + modification
        CloseHandle(hFile);
    }
#else
    // POSIX: utime
    struct utimbuf times;
    times.actime = epoch;
    times.modtime = epoch;
    int ret = utime(filePath.toUtf8().constData(), &times);
    if (ret != 0) {
        qWarning() << "[setFileTimes] utime failed for:" << filePath;
    }

    // macOS: 만든 날짜도 글의 시각으로(윈도우의 SetFileTime 과 같다)
    //   ★ 예전엔 파일마다 SetFile 을 띄웠다. 개발자 도구가 있어야 하는 옛 공구이고, UTC+9 로 만든 글자를 그 맥의 현지 시각으로
    //     읽어 일본 · 한국 밖의 맥에서는 시간대만큼 틀렸다. 시스템 호출은 초(epoch)를 그대로 받는다.
    //     지원하지 않는 디스크(일부 NAS)면 조용히 넘어간다 — 수정 날짜는 위에서 이미 맞췄다.
#ifdef Q_OS_MACOS
    {
        struct attrlist al;
        memset(&al, 0, sizeof(al));
        al.bitmapcount = ATTR_BIT_MAP_COUNT;
        al.commonattr = ATTR_CMN_CRTIME;
        struct timespec crt;
        crt.tv_sec = static_cast<time_t>(epoch);
        crt.tv_nsec = 0;
        setattrlist(filePath.toUtf8().constData(), &al, &crt, sizeof(crt), 0);
    }
#endif
#endif  // Q_OS_WIN
}

void setFileTimes(const QString &filePath, const QString &timestampStr)
{
    QDateTime dt = parseISODate(timestampStr);
    if (dt.isValid()) {
        setFileTimes(filePath, dt);
    }
}

// ═════════════════════════════════════════════════════════════════════════
// ANSI 로 안전한 경로 (Windows 전용 — 맥에서는 no-op)
// ═════════════════════════════════════════════════════════════════════════
// exiftool.exe 는 PAR 로 묶인 perl 실행 파일이라 argv 를 시스템 ANSI 코드페이지로 받는다.
// 경로에 그 코드페이지로 표현할 수 없는 문자가 있으면 '?' 로 뭉개져, 자기 옆의
// exiftool_files\perl5*.dll 도 대상 파일도 찾지 못하고 종료 코드 1 로 죽는다.
// 설치 기본 경로가 {localappdata}\Programs\Predormition 이라 Windows 사용자 이름이
// 한글·일본어면 일반 사용자 환경에서 그대로 재현된다.
// 맥은 argv 가 UTF-8 이라 이 문제가 없다. 두 트리를 같은 모양으로 두기 위해 함께 둔다.
#ifdef Q_OS_WIN
static bool ansiRepresentable(const QString &p)
{
    if (GetACP() == CP_UTF8) return true;   // ACP 가 UTF-8 이면 뭉개질 일이 없다
    QVarLengthArray<wchar_t, 512> w(p.length() + 1);
    const int len = p.toWCharArray(w.data());
    w[len] = L'\0';
    const int need = WideCharToMultiByte(CP_ACP, 0, w.data(), -1, nullptr, 0, nullptr, nullptr);
    if (need <= 0) return false;
    QVarLengthArray<char, 1024> buf(need);
    BOOL usedDefault = FALSE;
    const int n = WideCharToMultiByte(CP_ACP, WC_NO_BEST_FIT_CHARS, w.data(), -1,
                                      buf.data(), need, nullptr, &usedDefault);
    return n > 0 && !usedDefault;   // 대체 문자가 쓰였다면 표현 불가
}
#endif

QString ansiSafePath(const QString &path)
{
#ifdef Q_OS_WIN
    if (path.isEmpty() || ansiRepresentable(path)) return path;

    const QString native = QDir::toNativeSeparators(path);
    QVarLengthArray<wchar_t, 512> w(native.length() + 1);
    const int len = native.toWCharArray(w.data());
    w[len] = L'\0';

    const DWORD need = GetShortPathNameW(w.data(), nullptr, 0);
    if (need == 0) return path;
    QVarLengthArray<wchar_t, 512> shortBuf(static_cast<int>(need));
    if (GetShortPathNameW(w.data(), shortBuf.data(), need) == 0) return path;

    const QString shortPath = QString::fromWCharArray(shortBuf.data());
    if (!ansiRepresentable(shortPath)) {
        qWarning() << "[Common] 경로에 ANSI 로 표현 못 하는 문자가 있는데 8.3 단축 경로도 없습니다."
                   << "exiftool 이 실패할 수 있습니다:" << path;
        return path;
    }
    return shortPath;
#else
    return path;
#endif
}

// exiftool 실행 방법 — 한 곳에서만 정한다(선언부 주석 참고).
namespace {
// exiftool 실행 방법을 한 번만 정해서 들고 있는다.
//   ★ 왜 구조체 하나로 묶어 함수 지역 static 으로 두나.
//     예전엔 static QString 넷을 두고 "비었으면 채운다" 로 썼다. 그런데 EXIF 는
//     여러 수집 스레드가 동시에 쓴다. 두 스레드가 같이 '비었다' 를 보면 둘 다
//     채우기에 들어가고, QString 대입은 원자적이지 않아 찢어진 값을 읽을 수 있다.
//     C++11 부터 함수 지역 static 의 '초기화' 는 한 번만·스레드 안전하게 일어난다.
//     그 보장을 받으려면 대입이 아니라 초기화여야 한다.
struct ExiftoolWay {
    QString program;        // 실제로 띄울 것 (perl 또는 exiftool)
    QStringList lead;       // 그 앞에 붙일 인자 (-I… + exiftool 스크립트 경로)
};

ExiftoolWay resolveExiftoolWay()
{
    ExiftoolWay w;
    const QString bundledExiftool = bundledResourcesDir() + "/tools/exiftool/exiftool";
    if (!QFile::exists(bundledExiftool)) {
        QStringList candidates = {
#ifdef Q_OS_WIN
            QCoreApplication::applicationDirPath() + "/exiftool.exe",
#endif
            "/opt/homebrew/bin/exiftool",
            "/usr/local/bin/exiftool",
            "/usr/bin/exiftool",
        };
        for (const QString &c : candidates)
            if (QFile::exists(c)) { w.program = c; break; }
        if (w.program.isEmpty()) w.program = QStringLiteral("exiftool");
        qInfo() << "[Common] system exiftool:" << w.program;
        return w;                       // lead 비어 있음 = perl 안 거침
    }

#ifdef Q_OS_WIN
    // 윈도우 번들은 exe 라 perl 을 거치지 않는다.
    w.program = bundledExiftool;
    return w;
#else
    // ★ 예전엔 exiftool 모듈 경로로 ".../lib/perl5" 를 넘겼는데 그런 폴더는 없다.
    //   실제 위치는 .../tools/exiftool/lib (그 밑에 Image/ · File/).
    //   exiftool 스크립트가 스스로 자기 lib 을 찾아 주는 덕에 티가 안 났을 뿐,
    //   우리가 준 -I 는 내내 허공을 가리키고 있었다.
    const QString exiftoolLib = bundledResourcesDir() + "/tools/exiftool/lib";

    // ★ 번들 perl 우선. Apple 은 /usr/bin/perl 을 언젠가 뺀다고 예고했다.
    //   그날 EXIF 기록이 통째로 죽지 않도록 perl 을 들고 다닌다.
    QString perl = bundledResourcesDir() + "/tools/perl/bin/perl";
    QStringList coreIncs;
    // ★ '파일이 있다' 와 '실제로 뜬다' 는 다르다. 서명이 깨졌거나 libperl 이 빠지면
    //   파일은 그대로 있는데 커널이 실행을 거부한다. 그때 시스템 perl 로 물러나지
    //   않으면 EXIF 가 통째로 죽는다 — 들고 다니는 것이 오히려 해가 된다.
    //   한 번만 물어본다(결과는 이 함수째로 캐시된다).
    auto perlRuns = [](const QString &p) {
        QProcess t;
        t.setProcessEnvironment(bundledProcessEnv());
        t.start(p, {"-e", "1"});
        if (!t.waitForStarted(3000)) return false;
        if (!t.waitForFinished(5000)) { t.kill(); return false; }
        return t.exitStatus() == QProcess::NormalExit && t.exitCode() == 0;
    };
    if (QFile::exists(perl) && !perlRuns(perl)) {
        qWarning() << "[Common] 번들 perl 이 실행되지 않습니다 — 시스템 perl 로 물러납니다:" << perl;
        perl.clear();
    }
    if (!perl.isEmpty() && QFile::exists(perl)) {
        const QString core = bundledResourcesDir() + "/tools/perl/lib";
        // 아키텍처 폴더 이름(darwin-thread-multi-2level)을 코드에 박지 않는다.
        // perl 판이 바뀌면 이름도 바뀐다 — 실제로 있는 것을 찾아 넣는다.
        for (const QString &d : QDir(core).entryList(QStringList() << "darwin*",
                                                     QDir::Dirs | QDir::NoDotAndDotDot))
            coreIncs << (core + "/" + d);
        coreIncs << core;
    } else {
        perl.clear();
        for (const QString &p : {QStringLiteral("/usr/bin/perl"),
                                 QStringLiteral("/usr/local/bin/perl"),
                                 QStringLiteral("/opt/homebrew/bin/perl")}) {
            if (QFile::exists(p)) { perl = p; break; }
        }
        if (perl.isEmpty()) perl = QStringLiteral("perl");
    }
    w.program = perl;
    for (const QString &inc : coreIncs) w.lead << ("-I" + inc);
    w.lead << ("-I" + exiftoolLib);
    w.lead << bundledExiftool;
    qInfo() << "[Common] exiftool:" << bundledExiftool << "perl:" << perl
            << (coreIncs.isEmpty() ? "(시스템 perl)" : "(번들 perl)");
    return w;
#endif
}
} // namespace

QString exiftoolProgram(QStringList *leadingArgs)
{
    static const ExiftoolWay way = resolveExiftoolWay();   // 1회·스레드 안전
    if (leadingArgs) *leadingArgs = way.lead;
    return way.program;
}

int addExifMetadata(const QString &imagePath, const QString &artist,
                     const QString &description, const QString &copyright,
                     const QString &comment, const QString &dateStr)
{
    // Process image + video files (exiftool supports both)
    QString lower = imagePath.toLower();
    bool isImage = lower.endsWith(".jpg") || lower.endsWith(".jpeg") || lower.endsWith(".png") ||
                   lower.endsWith(".tiff") || lower.endsWith(".webp");
    // ★ exiftool 은 WebM · MKV · AVI 에 쓰지 못한다(13.59 -listwf 실측 — 읽기만). 예전엔 넘겨서 늘 오류(-1)였고, 유튜브 뒤처리가
    //   그것을 '실패' 로 보아 그런 영상마다 한 판을 더 돌렸다(검토). 쓸 수 없는 형식은 '해당 없음'(0)이다.
    bool isVideo = lower.endsWith(".mp4") || lower.endsWith(".mov") || lower.endsWith(".m4v");
    if (!isImage && !isVideo) return 0;

    // Check exiftool availability (only once)
    static int exiftoolAvailable = -1;
    // ★ exiftool 을 띄우지 못하는 것은 '해당 없음' 이 아니다 — 유튜브 뒤처리가 그것을 '마침' 으로 적으면 번들이 고쳐진 뒤에도
    //   그 영상들의 EXIF 를 영영 적지 않았다(검토). 따로 알린다(-2).
    if (exiftoolAvailable == 0) return -2;

    // Parse date → JST EXIF format
    QDateTime dt = parseISODate(dateStr);
    QString exifDate;
    if (dt.isValid()) {
        dt = dt.toUTC().addSecs(9 * 3600);  // UTC+9 (JST)
        exifDate = dt.toString("yyyy:MM:dd HH:mm:ss");
    }

    QStringList args = {"-overwrite_original"};
    if (!artist.isEmpty())     args << ("-Artist=" + artist);
    if (!description.isEmpty()) args << ("-ImageDescription=" + description);
    if (!copyright.isEmpty())  args << ("-Copyright=" + copyright);
    if (!comment.isEmpty())    args << ("-UserComment=" + comment);
    if (!exifDate.isEmpty()) {
        if (isVideo) {
            // 비디오: CreateDate + MediaCreateDate
            args << ("-CreateDate=" + exifDate);
            args << ("-MediaCreateDate=" + exifDate);
            args << ("-ModifyDate=" + exifDate);
        } else {
            args << ("-DateTimeOriginal=" + exifDate);
        }
    }
    // ★ 대상 파일 경로는 반드시 원본(긴 경로)을 넘긴다. 8.3 단축 경로를 넘기면
    //   -overwrite_original 이 그 이름으로 되돌려 써서 사용자 파일이 8.3 이름으로
    //   개명된다 (실측: 테스트이미지.jpg → 75CF~1.JPG). 아카이빙 앱에서는 자료 손상이다.
    args << imagePath;

    QProcess proc;
    proc.setProcessEnvironment(bundledProcessEnv());
    QStringList lead;
    const QString prog = exiftoolProgram(&lead);
    if (!lead.isEmpty()) {
        // 번들 exiftool: perl -I<코어> -I<exiftool lib> exiftool <args>
        QStringList perlArgs = lead;
        perlArgs.append(args);
        proc.start(prog, perlArgs);
    } else {
#ifdef Q_OS_WIN
        // ★ Windows: 인자를 UTF-8 argfile 로 넘긴다. exiftool.exe 는 argv 를 시스템 ANSI
        //   코드페이지로 받으므로 그대로 넘기면 일본어·한글 값과 경로가 '?' 로 뭉개진다.
        //   실행 파일 경로만 8.3 로 넘긴다(자기 exiftool_files 를 찾아야 하므로).
        //   맥은 argv 가 UTF-8 이고 perl 경유라 이 경로를 타지 않는다.
        QTemporaryFile argFile(QDir::tempPath() + "/" + QStringLiteral(APP_NAME_ASCII).toLower() + "_exif_XXXXXX.args");
        argFile.setAutoRemove(true);
        if (!argFile.open()) {
            qWarning() << "[Common] exiftool argfile 을 만들지 못했습니다 — EXIF 기록을 건너뜁니다";
            return -1;
        }
        {
            QTextStream ts(&argFile);
            ts.setEncoding(QStringConverter::Utf8);
            ts << "-charset\nfilename=UTF8\n-charset\nUTF8\n";
            for (const QString &a : args) ts << a << "\n";
        }
        argFile.close();
        proc.start(ansiSafePath(prog), {"-@", ansiSafePath(argFile.fileName())});
#else
        proc.start(prog, args);
#endif
    }
    if (!proc.waitForStarted(3000)) {
        if (exiftoolAvailable == -1) {
            qWarning() << "[Common] exiftool not found — EXIF metadata disabled"
                       << "prog:" << prog << "lead:" << lead.join(' ')
                       << "error:" << proc.errorString();
            exiftoolAvailable = 0;
        }
        return -2;
    }
    exiftoolAvailable = 1;
    // ★ 큰 영상은 exiftool 이 파일을 통째로 다시 쓰므로 10초로는 모자랐다 — 끊기면 <파일>_exiftool_tmp 반쪽이 남는다
    //   (원본은 그대로). 크기에 맞춰 기다리고(100MB 당 10초, 최대 10분), 그래도 끝나지 않으면 끊고 반쪽을 치운다.
    const qint64 sizeMB = QFileInfo(imagePath).size() / (1024 * 1024);
    const int waitMs = int(std::min<qint64>(600000, 10000 + sizeMB * 100));   // 100MB 당 10초, 최대 10분
    if (!proc.waitForFinished(waitMs)) {
        proc.kill();
        proc.waitForFinished(5000);
        QFile::remove(imagePath + "_exiftool_tmp");
        qWarning().noquote() << "[Common] exiftool 시간 초과 — 끊고 반쪽 임시 파일을 치웠습니다:" << QFileInfo(imagePath).fileName();
        return -1;
    }
    if (proc.exitStatus() != QProcess::NormalExit || proc.exitCode() != 0) {
        qWarning() << "[Common] exiftool error:" << proc.readAllStandardError().trimmed();
        return -1;
    }
    return 1;
}

// ─── Cross-platform path helpers ───

QString bundledResourcesDir()
{
    QString appDir = QCoreApplication::applicationDirPath();
#ifdef Q_OS_MACOS
    return appDir + "/../Resources";
#else
    // Windows/Linux: resources are next to the executable
    return appDir;
#endif
}

// ★ 유니버설 빌드: arch 슬라이스별로 #if 가 각각 컴파일되므로 런타임 arch 에 맞는 접미사가 박힌다.
//   (arm64 슬라이스 → _arm64, x86_64 슬라이스 → _x86_64). Intel/Apple Silicon 둘 다 자체 python 사용.
#if defined(Q_OS_MACOS) && defined(__aarch64__)
#  define KAMERA_PY_ARCH "_arm64"
#elif defined(Q_OS_MACOS)
#  define KAMERA_PY_ARCH "_x86_64"
#else
#  define KAMERA_PY_ARCH ""
#endif


QString activePythonEnvDir()
{
#ifdef Q_OS_MACOS
    // ★★ 앱 내부(번들) 고정 — 외부 복사본은 쓰지 않는다.
    //
    //   예전엔 '번들이 쓰기가능하면 번들, 아니면 외부로 복사해서 그걸 쓴다' 였다.
    //   그런데 그 두 갈래가 층마다 다르게 가정돼 서로 어긋나 있었다. 실제로
    //   upgradePythonEnv() 는 "외부가 아니면 중단" 이라 번들을 쓰는 지금 상태에서는
    //   Python 업그레이드가 '항상' 중단됐다. 갈래가 둘이면 이런 어긋남이 계속 난다.
    //
    //   번들에 쓰면 codesign 봉인이 깨지지만, 설치 직후 resealAppBundle() 이 다시
    //   서명해 복구한다(인증서가 있으면 그것으로, 없으면 ad-hoc — 둘 다 실제로
    //   검증까지 통과하는 것을 확인했다).
    //
    //   번들이 읽기전용이면 예전처럼 몰래 외부로 새지 않는다. 그대로 번들을
    //   돌려주고, 설치·업그레이드 쪽에서 '쓸 수 없다' 고 분명히 알린다.
    //   조용히 다른 곳을 쓰는 것보다 안 되는 이유를 말하는 편이 낫다.
    QString bundled = bundledResourcesDir() + "/python_env" KAMERA_PY_ARCH;
    if (!QFile::exists(bundled + "/bin/python3"))
        bundled = bundledResourcesDir() + "/python_env";   // 구 번들/단일 arch 폴백
    return bundled;
#elif defined(Q_OS_WIN)
    return bundledResourcesDir() + "/python_env";
#else
    return bundledResourcesDir() + "/python_env";
#endif
}

bool pickPythonRelease(const QString &releaseJson, const QString &arch, int wantMajor, int wantMinor,
                       QString *url, QString *version)
{
    // install_only 타입의 URL 전부 수집 → 안정 버전 중 최신 선택.
    // ★ 버전 뒤 '\+' 강제 — python-build-standalone 안정판은 'cpython-3.14.3+20250612-...' 형식이라
    //   버전 바로 뒤가 '+'. 베타/rc(예: 'cpython-3.15.0b4+...')는 뒤가 'b4'라 제외됨.
    //   (이전 정규식은 '3.15.0b4' 에서 '3.15.0' 을 뽑아 베타를 안정판으로 오인·설치 → env 손상 원인)
    QRegularExpression urlRe(
        QString("\"browser_download_url\"\\s*:\\s*\"(https://[^\"]*cpython-(\\d+\\.\\d+\\.\\d+)\\+[^\"]*%1-install_only\\.tar\\.gz)\"")
            .arg(QRegularExpression::escape(arch)));
    auto it = urlRe.globalMatch(releaseJson);
    int bestPatch = -1;
    while (it.hasNext()) {
        const auto m = it.next();
        const QString u = m.captured(1);
        if (u.contains("freethreaded")) continue;
        const QStringList parts = m.captured(2).split('.');
        if (parts[0].toInt() != wantMajor || parts[1].toInt() != wantMinor) continue;
        if (parts[2].toInt() > bestPatch) {
            bestPatch = parts[2].toInt();
            *url = u;
            *version = m.captured(2);
        }
    }
    return bestPatch >= 0;
}

void recoverInterruptedPythonSwap()
{
#ifdef Q_OS_MACOS
    // python_env.old 는 교체가 다 끝나기 전에만 있다 — 있으면 끊긴 것이다.
    //   지금 python_env 는 모듈이 덜 깔린 새 환경이거나 비어 있으므로 비키고, 옛 환경을 되돌린다.
    for (const QString &name : {QStringLiteral("python_env" KAMERA_PY_ARCH), QStringLiteral("python_env")}) {
        const QString dir = bundledResourcesDir() + "/" + name;
        const QString dead = dir + ".dead";
        if (QFileInfo::exists(dir + ".new")) QDir(dir + ".new").removeRecursively();
        if (QFileInfo::exists(dead)) QDir(dead).removeRecursively();
        if (!QFileInfo::exists(dir + ".old/bin/python3")) {   // 파이썬이 없는 .old 는 되살릴 것이 아니다 — 번들 안에 남기지 않는다
            if (QFileInfo::exists(dir + ".old")) QDir(dir + ".old").removeRecursively();
            continue;
        }
        if (QFileInfo::exists(dir) && !QDir().rename(dir, dead)) continue;
        if (QDir().rename(dir + ".old", dir)) {
            QDir(dead).removeRecursively();
            qWarning().noquote() << "[python] 끊긴 교체를 되돌렸습니다:" << name;
        } else if (QFileInfo::exists(dead)) {
            QDir().rename(dead, dir);
        }
    }
#endif
}

QString bundledPythonPath()
{
#ifdef Q_OS_WIN
    return activePythonEnvDir() + "/python.exe";
#else
    return activePythonEnvDir() + "/bin/python3";
#endif
}

QString bundledToolsDir()
{
    return bundledResourcesDir() + "/tools";
}

// ── AI 자가수리: 편집가능 스크립트의 쓰기가능 override 위치 ──
//   AI 가 고친 스크립트는 여기에 저장된다(번들은 서명 봉인이라 못 씀). override 가 있으면
//   그걸 쓰고, 없으면 번들 원본을 쓴다(= 아무 것도 안 바꾸면 동작 무변화 → 안전).
QString scriptOverrideDir()
{
    return QStandardPaths::writableLocation(QStandardPaths::AppDataLocation) + "/script_overrides";
}
QString fileSha256Hex(const QString &path)
{
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly)) return QString();
    QCryptographicHash h(QCryptographicHash::Sha256);
    h.addData(&f);
    return QString::fromLatin1(h.result().toHex());
}

QString appBuildVersion()
{
    static const QString v = []() {
        const QString app = appBundlePath();
        if (!app.isEmpty()) {
            const QSettings plist(app + "/Contents/Info.plist", QSettings::NativeFormat);
            const QString bv = plist.value(QStringLiteral("CFBundleVersion")).toString().trimmed();
            if (!bv.isEmpty()) return bv;
        }
        return QStringLiteral(PREDORMITION_VERSION_STR);
    }();
    return v;
}

bool scriptOverrideStillValid(const QString &overridePath, const QString &bundledPath)
{
    if (!QFileInfo::exists(bundledPath)) return true;           // 비교할 원본이 없다
    QFile base(overridePath + ".base");
    if (base.open(QIODevice::ReadOnly))                          // 고칠 때의 원본 sha256
        return QString::fromLatin1(base.readAll()).trimmed() == fileSha256Hex(bundledPath);
    // .base 가 없는 옛 사본 — 원본보다 나중에 만든 것만(새 판을 깔면 원본이 더 새것이 된다)
    return QFileInfo(overridePath).lastModified() > QFileInfo(bundledPath).lastModified();
}

static QString bundledToolPathFor(const QString &name)
{
    const QString tools = bundledToolsDir();
    for (const QString &sub : { QString(), QStringLiteral("/archive") }) {
        const QString p = tools + sub + "/" + name;
        if (QFileInfo::exists(p)) return p;
    }
    return QString();
}

void retireStaleScriptOverrides()
{
    const QDir d(scriptOverrideDir());
    if (!d.exists()) return;
    for (const QFileInfo &fi : d.entryInfoList({QStringLiteral("*.py")}, QDir::Files)) {
        const QString bundled = bundledToolPathFor(fi.fileName());
        if (bundled.isEmpty() || scriptOverrideStillValid(fi.absoluteFilePath(), bundled)) continue;
        const QString aside = fi.absoluteFilePath() + ".stale";
        QFile::remove(aside);
        if (QFile::rename(fi.absoluteFilePath(), aside)) {
            QFile::rename(fi.absoluteFilePath() + ".base", aside + ".base");
            qWarning().noquote() << "[자가수리] 앱이 새 판이라 옛 사본을 쓰지 않습니다(옆으로 비킴):" << fi.fileName();
        }
    }
}

QString activeToolScriptPath(const QString &name)
{
    // 쓰는 순서: 서명이 맞은 고침 꾸러미 > 이 맥의 자가수리가 고친 것 > 번들 원본
    if (hotfixTools().contains(name)) {
        const QString hf = hotfixToolsDir() + "/" + name;
        if (QFileInfo::exists(hf)) return hf;
    }
    const QString ov = scriptOverrideDir() + "/" + name;
    if (QFileInfo::exists(ov) && scriptOverrideStillValid(ov, bundledToolPathFor(name))) return ov;

    // 번들 원본 찾기.
    //   tools/ 바로 밑에만 있는 게 아니다 — CMake 는 보관함 스크립트를
    //   tools/archive/ 하위에 넣는다(archive_ask.py, archive_index.py).
    //   예전엔 tools/ 만 봐서 그 둘의 원본을 못 찾았고, AI 자가수리 화면이
    //   빈 편집기를 띄웠다(내용이 빈 문자열로 왔다). 하위 폴더도 본다.
    const QString tools = bundledToolsDir();
    const QStringList subs = { QString(), QStringLiteral("/archive") };
    for (const QString &sub : subs) {
        const QString p = tools + sub + "/" + name;
        if (QFileInfo::exists(p)) return p;
    }
    // 못 찾으면 예전과 같은 경로를 돌려준다(호출부가 존재 여부를 다시 확인한다).
    return tools + "/" + name;
}

// ── 외부 서비스 상수 런타임 오버라이드 ────────────────────────────────────────
//   X(트위터)의 GraphQL query ID·Bearer 토큰처럼 '언젠가 반드시 바뀌는' 값을 코드에서
//   분리한다. 파일이 없거나 키가 없으면 코드 기본값을 그대로 쓰므로 기존 동작과 동일하다.
QString apiOverridesPath()
{
    return QStandardPaths::writableLocation(QStandardPaths::AppDataLocation) + "/api_overrides.json";
}

static QJsonObject loadApiOverrides()
{
    static QMutex mu;
    static QJsonObject cache;
    static QDateTime cachedAt;
    QMutexLocker lock(&mu);

    const QString p = apiOverridesPath();
    const QFileInfo fi(p);
    if (!fi.exists()) { cache = QJsonObject(); return cache; }
    // 파일이 바뀌었을 때만 다시 읽는다(수집 루프에서 자주 불리므로).
    if (cachedAt.isValid() && fi.lastModified() <= cachedAt) return cache;

    QFile f(p);
    if (f.open(QIODevice::ReadOnly)) {
        const QJsonDocument d = QJsonDocument::fromJson(f.readAll());
        f.close();
        if (d.isObject()) { cache = d.object(); cachedAt = fi.lastModified(); }
    }
    return cache;
}

QString apiOverride(const QString &key, const QString &builtinDefault)
{
    // 순서: 이 맥에서 손으로(또는 스스로 되살리며) 넣은 값 > 고침 꾸러미 > 코드에 박힌 기본값
    const QJsonObject o = loadApiOverrides();
    const QString v = o.value(key).toString();
    if (!v.isEmpty()) return v;
    const QString r = remoteOverride(key);
    return r.isEmpty() ? builtinDefault : r;
}

// ── 고침 꾸러미 ────────────────────────────────────────────────────────────
namespace {
QReadWriteLock g_hotfixLock;
QHash<QString, QString> g_remoteOverrides;
QHash<QString, QStringList> g_shapeAliases;
QList<HotfixRule> g_remoteRules;
std::atomic<bool> g_hasAliases{false};

// 열쇠마다 받아도 되는 값의 모양. 여기 없는 열쇠는 받지 않는다.
bool overrideValueOk(const QString &key, const QString &v, QString *why)
{
    static const QRegularExpression twPath(R"(^/i/api/graphql/[A-Za-z0-9_-]{10,40}/[A-Za-z]{3,40}$)");
    static const QRegularExpression bearer(R"(^[A-Za-z0-9%_=-]{40,300}$)");
    static const QRegularExpression docId(R"(^\d{8,25}$)");
    static const QRegularExpression providers(R"(^__relay_internal__pv__[A-Za-z0-9_]+relayprovider(,__relay_internal__pv__[A-Za-z0-9_]+relayprovider){0,30}$)");
    if (key == QLatin1String("twitter.bearer")) {
        if (bearer.match(v).hasMatch()) return true;
        *why = QStringLiteral("bearer 모양이 아님"); return false;
    }
    if (key.startsWith(QLatin1String("twitter."))) {
        // 경로만 받는다 — 주소를 통째로 받으면 요청(과 쿠키)을 딴 곳으로 돌릴 수 있다
        if (twPath.match(v).hasMatch()) return true;
        *why = QStringLiteral("x.com GraphQL 경로 모양이 아님"); return false;
    }
    if (key.startsWith(QLatin1String("instagram.")) && key.endsWith(QLatin1String("DocId"))) {
        if (docId.match(v).hasMatch()) return true;
        *why = QStringLiteral("doc_id 는 숫자여야 함"); return false;
    }
    if (key.startsWith(QLatin1String("instagram.")) && key.endsWith(QLatin1String("Providers"))) {
        if (providers.match(v).hasMatch()) return true;
        *why = QStringLiteral("provider 이름 목록 모양이 아님"); return false;
    }
    *why = QStringLiteral("모르는 열쇠");
    return false;
}

// 수리 규칙의 글 — 링크·연락처·비밀을 달라는 글이 끼면 받지 않는다(낚시 막기)
bool ruleTextOk(const QString &s)
{
    static const QRegularExpression bad(R"(://|www\.|https?|@|토큰\s*값|비밀번호|password|cookie\s*값|붙여넣)",
                                        QRegularExpression::CaseInsensitiveOption);
    return !s.isEmpty() && s.size() <= 220 && !bad.match(s).hasMatch();
}
} // namespace

HotfixApplyResult applyHotfix(const QJsonObject &overrides, const QJsonObject &aliases,
                              const QJsonArray &rules, bool dryRun)
{
    HotfixApplyResult res;
    QHash<QString, QString> ov;
    for (auto it = overrides.constBegin(); it != overrides.constEnd(); ++it) {
        const QString v = it.value().toString();
        QString why;
        if (overrideValueOk(it.key(), v, &why)) ov.insert(it.key(), v);
        else res.rejected << QStringLiteral("값 %1 — %2").arg(it.key(), why);
    }
    static const QRegularExpression name(R"(^[A-Za-z0-9_]{1,64}$)");
    QHash<QString, QStringList> al;
    for (auto it = aliases.constBegin(); it != aliases.constEnd() && al.size() < 500; ++it) {
        if (!name.match(it.key()).hasMatch()) { res.rejected << QStringLiteral("별명 열쇠 %1").arg(it.key().left(40)); continue; }
        QStringList vs;
        for (const auto &v : it.value().toArray()) {
            const QString s = v.toString();
            if (name.match(s).hasMatch() && !vs.contains(s) && vs.size() < 40) vs << s;
            else res.rejected << QStringLiteral("별명 %1→%2").arg(it.key(), s.left(40));
        }
        if (!vs.isEmpty()) al.insert(it.key(), vs);
    }
    // 무늬는 글자 그대로의 대안(가|나|다)만 — 겹친 반복 같은 복잡한 정규식은 앱을 멈추게 할 수 있다
    static const QRegularExpression literalAlts(R"(^[^()*+?{}\[\]\\|]{2,80}(\|[^()*+?{}\[\]\\|]{2,80}){0,20}$)");
    static const QStringList okActions = {QString(), QStringLiteral("refreshAllTokens"),
                                          QStringLiteral("updateModules"), QStringLiteral("repairPython")};
    QList<HotfixRule> rl;
    for (const auto &v : rules) {
        const QJsonObject o = v.toObject();
        const QString pat = o.value("pattern").toString();
        const QString cause = o.value("cause").toString(), advice = o.value("advice").toString();
        const QString action = o.value("action").toString();
        if (!literalAlts.match(pat).hasMatch()) { res.rejected << QStringLiteral("규칙 무늬 %1").arg(pat.left(40)); continue; }
        if (!okActions.contains(action)) { res.rejected << QStringLiteral("규칙 할 일 %1").arg(action.left(40)); continue; }
        if (!ruleTextOk(cause) || !ruleTextOk(advice)) { res.rejected << QStringLiteral("규칙 글 %1").arg(cause.left(40)); continue; }
        QRegularExpression re(pat, QRegularExpression::CaseInsensitiveOption);
        if (!re.isValid()) { res.rejected << QStringLiteral("규칙 무늬 %1").arg(pat.left(40)); continue; }
        rl.append({re, cause, advice, action});
        if (rl.size() >= 200) break;
    }
    res.overrides = ov.size(); res.aliases = al.size(); res.rules = rl.size();
    if (!dryRun) {
        QWriteLocker lk(&g_hotfixLock);
        g_remoteOverrides = ov; g_shapeAliases = al; g_remoteRules = rl;
        g_hasAliases.store(!al.isEmpty());
    }
    return res;
}

QString remoteOverride(const QString &key)
{
    QReadLocker lk(&g_hotfixLock);
    return g_remoteOverrides.value(key);
}

QStringList shapeAliasesFor(const QStringList &keys)
{
    if (!g_hasAliases.load(std::memory_order_relaxed)) return keys;   // 대개 여기서 끝난다(빠른 길)
    QStringList out = keys;
    QReadLocker lk(&g_hotfixLock);
    for (const QString &k : keys)
        for (const QString &a : g_shapeAliases.value(k))
            if (!out.contains(a)) out << a;
    return out;
}

QList<HotfixRule> remoteRepairRules()
{
    QReadLocker lk(&g_hotfixLock);
    return g_remoteRules;
}

QString hotfixDir()
{
    return QStandardPaths::writableLocation(QStandardPaths::AppDataLocation) + "/hotfix";
}

namespace { QHash<QString, QString> g_hotfixTools; }
QString hotfixToolsDir() { return hotfixDir() + "/tools"; }
void setHotfixTools(const QHash<QString, QString> &m) { QWriteLocker lk(&g_hotfixLock); g_hotfixTools = m; }
QHash<QString, QString> hotfixTools() { QReadLocker lk(&g_hotfixLock); return g_hotfixTools; }

// ── 프록시(VPN) ────────────────────────────────────────────────────────────
namespace {
struct ProxyCfg {
    bool enabled = false;
    QString host, user, pass;
    int port = 1080;
    // ★ 연결 방식 — 이름 붙은 프로필에는 HTTP 프록시도 들어온다(윈도우 프로필의 type).
    //   예전엔 SOCKS5 만 받았으므로 비면 socks5 로 본다.
    QString type = QStringLiteral("socks5");
};
QMutex   g_proxyMutex;
ProxyCfg g_proxy;                 // 전역(기본) 프록시 — 계정별 지정이 없을 때 쓴다

// ★ 계정마다 다른 프록시를 쓰려면 '스레드마다 다른 값' 이어야 한다.
//   수집은 스레드로 병렬로 돈다(병렬 다중 수집). 전역 하나만 두고 계정마다
//   바꿔 끼우면, 동시에 도는 두 수집이 서로의 설정을 덮어써서 엉뚱한 IP 로 나간다.
//   그래서 수집 스레드가 자기 것을 들고, 지정이 없으면 전역으로 떨어진다.
thread_local ProxyCfg *t_proxy = nullptr;

// 중계기는 '상위 프록시마다' 하나씩 둔다. 계정별로 상위가 다르면 중계기도 달라야
// 한다 — 하나를 돌려쓰면 모든 계정이 같은 IP 로 나간다(계정별 지정이 무의미해진다).
struct Relay { QProcess *proc = nullptr; int port = 0; };
QHash<QString, Relay> g_relays;   // 키: 상위 프록시 서명(host:port:user)
}

// 지금 이 스레드에 적용되는 프록시. 스레드 지정이 있으면 그것, 없으면 전역.
static ProxyCfg effectiveProxy()
{
    if (t_proxy) return *t_proxy;
    QMutexLocker lock(&g_proxyMutex);
    return g_proxy;
}

static QString proxySignature(const ProxyCfg &c)
{
    // ★ 종류도 서명에 넣는다 — 같은 주소라도 SOCKS5 와 HTTP 는 다른 중계기여야 한다.
    // ★ 비밀번호의 지문도 넣는다(값 자체는 넣지 않는다). 프로필의 비밀번호를 고친 뒤에도 옛 중계기가
    //   옛 비밀번호로 계속 쓰였다 — 연결 시험은 새 비밀번호로 통과하는데 캡처만 실패했다.
    const QString passTag = QString::fromLatin1(
        QCryptographicHash::hash(c.pass.toUtf8(), QCryptographicHash::Sha256).toHex().left(12));
    return c.type + QStringLiteral("://") + c.host + QLatin1Char(':') + QString::number(c.port)
         + QLatin1Char(':') + c.user + QLatin1Char('#') + passTag;
}

void setThreadProxy(bool enabled, const QString &host, int port,
                    const QString &user, const QString &pass, const QString &type)
{
    clearThreadProxy();
    t_proxy = new ProxyCfg{enabled, host, user, pass, port,
                           type.isEmpty() ? QStringLiteral("socks5") : type.toLower()};
}

void clearThreadProxy()
{
    delete t_proxy;
    t_proxy = nullptr;
}

void setProxyConfig(bool enabled, const QString &host, int port,
                    const QString &user, const QString &pass, const QString &type)
{
    const QString t = type.isEmpty() ? QStringLiteral("socks5") : type.toLower();
    QMutexLocker lock(&g_proxyMutex);
    const bool changed = (g_proxy.enabled != enabled) || (g_proxy.host != host)
                      || (g_proxy.port != port) || (g_proxy.user != user)
                      || (g_proxy.pass != pass) || (g_proxy.type != t);
    g_proxy = {enabled, host, user, pass, port, t};
    if (changed) {     // 설정이 바뀌면 중계기를 모두 정리한다(다음 요청 때 새로 뜬다)
        for (auto it = g_relays.begin(); it != g_relays.end(); ++it) {
            if (!it->proc) continue;
            it->proc->kill();
            it->proc->waitForFinished(2000);
            it->proc->deleteLater();
        }
        g_relays.clear();
    }
}

bool proxyEnabled()
{
    const ProxyCfg c = effectiveProxy();
    return c.enabled && !c.host.isEmpty() && c.port > 0;
}

QString proxyUrl()
{
    const ProxyCfg c = effectiveProxy();
    if (!c.enabled || c.host.isEmpty() || c.port <= 0) return QString();
    // ★ HTTPS 프록시(프록시까지 TLS)는 Qt 도 파이썬 urllib 도 말하지 못한다 — 그대로 넘기면 평문으로
    //   붙어 아이디·비밀번호가 그대로 흘렀다. 중계기(socks_relay.py)만 상위에 TLS 로 붙는다.
    //   그래서 https 는 언제나 중계기 주소(127.0.0.1 · 자격증명 없음)를 준다.
    //   중계기를 못 띄우면 빈 값이다 — 부르는 쪽(HttpClient·bundledProcessEnv)이 닫힌 길로 막는다.
    if (c.type == QLatin1String("https")) return proxyLocalRelayUrl();
    QString auth;
    if (!c.user.isEmpty()) {
        auth = QString::fromLatin1(QUrl::toPercentEncoding(c.user) + ":"
                                   + QUrl::toPercentEncoding(c.pass) + "@");
    }
    // 프로필의 종류를 그대로 scheme 으로 쓴다 — httpx·yt-dlp·curl 이 모두 이 모양을 읽는다.
    // ★ 이어 붙인다. arg() 를 겹쳐 쓰면 비밀번호의 퍼센트 코드(%2F · %3A …)를 다음 arg() 가
    //   자리표시로 읽어 비밀번호와 포트가 함께 깨졌다('/' 나 ':' 가 든 비밀번호).
    return (c.type.isEmpty() ? QStringLiteral("socks5") : c.type) + QStringLiteral("://")
         + auth + c.host + QLatin1Char(':') + QString::number(c.port);
}

QString proxyExitTag()
{
    if (!proxyEnabled()) return QString();
    const ProxyCfg c = effectiveProxy();
    const QString id = c.type + QStringLiteral("://") + c.host + QLatin1Char(':')
                     + QString::number(c.port) + QLatin1Char(':') + c.user;
    return QString::fromLatin1(QCryptographicHash::hash(id.toUtf8(), QCryptographicHash::Sha256).toHex().left(10));
}

QString proxyLocalRelayUrl()
{
    if (!proxyEnabled()) return QString();
    const ProxyCfg cfg = effectiveProxy();
    // ★ 인증 없는 HTTP(S) 프록시는 중계기가 필요 없다 — 크로미움이 그대로 받는다.
    //   인증이 붙은 HTTP 프록시는 중계기가 상위로 HTTP CONNECT 를 쓴다(socks_relay.py).
    //   HTTPS 는 인증이 없어도 중계기로 간다 — Qt·파이썬 쪽(proxyUrl)이 이 주소를 같이 쓰기 때문이다.
    if (cfg.type == QLatin1String("http") && cfg.user.isEmpty())
        return QStringLiteral("http://") + cfg.host + QLatin1Char(':') + QString::number(cfg.port);
    const QString sig = proxySignature(cfg);
    {
        QMutexLocker lock(&g_proxyMutex);
        const Relay r = g_relays.value(sig);
        if (r.proc && r.proc->state() != QProcess::NotRunning && r.port > 0)
            return QStringLiteral("socks5://127.0.0.1:%1").arg(r.port);
    }

    const QString script = activeToolScriptPath(QStringLiteral("socks_relay.py"));
    const QString python = bundledPythonPath();
    if (!QFileInfo::exists(script) || !QFileInfo::exists(python)) {
        qWarning() << "[proxy] 중계기를 띄울 수 없습니다 — 스크립트나 파이썬이 없습니다";
        return QString();
    }

    // ★ 잠금을 쥐지 않은 채 띄운다.
    //   예전엔 여기서 잠금을 잡고 기동(최대 5초)과 준비 신호(최대 8초)를 기다렸다.
    //   그동안 다른 수집 스레드의 effectiveProxy() 조회가 전부 이 잠금에서 멈췄다 —
    //   병렬 수집이 최대 13초씩 통째로 얼어붙는다.
    //   대신 마지막에 잠금을 짧게 잡고, 그 사이 남이 먼저 만들었으면 내 것을 버린다.
    auto *p = new QProcess();
    p->setProcessEnvironment(QProcessEnvironment::systemEnvironment());
    p->start(python, {script, QStringLiteral("--stdin-args")});
    if (!p->waitForStarted(5000)) { p->deleteLater(); return QString(); }

    // ★ 자격증명은 stdin 첫 줄로만 넘긴다 — 명령줄에 실으면 ps 로 남이 읽는다.
    // type 은 상위 프록시의 종류 — 중계기가 SOCKS5 와 HTTP CONNECT 를 이것으로 가른다.
    QJsonObject init{{"listen_port", 0}, {"type", cfg.type},
                     {"host", cfg.host}, {"port", cfg.port},
                     {"user", cfg.user}, {"pass", cfg.pass}};
    p->write(QJsonDocument(init).toJson(QJsonDocument::Compact) + "\n");
    p->waitForBytesWritten(3000);

    // 준비 신호를 기다린다.
    int port = 0;
    QByteArray acc;
    while (p->waitForReadyRead(8000)) {
        acc += p->readAllStandardOutput();
        const int nl = acc.indexOf('\n');
        if (nl < 0) continue;
        const QJsonObject o = QJsonDocument::fromJson(acc.left(nl)).object();
        if (o.value("ready").toBool()) { port = o.value("port").toInt(); }
        break;
    }
    if (port <= 0) {
        qWarning() << "[proxy] 중계기가 준비되지 않았습니다";
        p->kill(); p->waitForFinished(2000); p->deleteLater();
        return QString();
    }
    {
        QMutexLocker lock(&g_proxyMutex);
        // 기다리는 사이에 다른 스레드가 같은 상위 프록시로 먼저 띄웠을 수 있다.
        const Relay other = g_relays.value(sig);
        if (other.proc && other.proc->state() != QProcess::NotRunning && other.port > 0) {
            lock.unlock();
            p->kill(); p->waitForFinished(2000); p->deleteLater();
            return QStringLiteral("socks5://127.0.0.1:%1").arg(other.port);
        }
        g_relays.insert(sig, Relay{p, port});
    }
    qInfo() << "[proxy] 로컬 중계기 준비 — 127.0.0.1:" << port
            << "(상위" << cfg.host << ")";
    return QStringLiteral("socks5://127.0.0.1:%1").arg(port);
}

void stopProxyRelay()
{
    QMutexLocker lock(&g_proxyMutex);
    for (auto it = g_relays.begin(); it != g_relays.end(); ++it) {
        if (!it->proc) continue;
        it->proc->kill();
        it->proc->waitForFinished(2000);
        it->proc->deleteLater();
    }
    g_relays.clear();
}

// 설치된 브라우저의 판을 읽는다. 없으면 번들 크로미움, 그것도 없으면 안전한 최신값.
static QString detectChromeMajor()
{
    const QStringList plists = {
        QStringLiteral("/Applications/Google Chrome.app/Contents/Info.plist"),
        QDir::homePath() + QStringLiteral("/Applications/Google Chrome.app/Contents/Info.plist"),
        bundledResourcesDir() + QStringLiteral("/chromium/Chromium.app/Contents/Info.plist"),
    };
    for (const QString &pl : plists) {
        if (!QFileInfo::exists(pl)) continue;
        QProcess p;
        p.start("/usr/libexec/PlistBuddy", {"-c", "Print :CFBundleShortVersionString", pl});
        p.waitForFinished(4000);
        const QString v = QString::fromUtf8(p.readAllStandardOutput()).trimmed();
        const QString major = v.section('.', 0, 0);
        bool okNum = false;
        const int n = major.toInt(&okNum);
        if (okNum && n >= 100) return major;      // 100 미만이면 뭔가 잘못 읽은 것
    }
    return QString();
}

QString browserUserAgent()
{
    // ★ 함수 안 정적 변수의 초기화 — C++ 이 한 번만, 스레드에 안전하게 한다. 예전엔 평범한 정적 QString 을 나중에 채워,
    //   병렬 수집의 첫 요청들이 동시에 쓰고 읽으면 깨질 수 있었다(UA 를 주지 않은 요청도 이제 이리로 온다 — 검토).
    static const QString ua = []() {
        QString major = detectChromeMajor();
        if (major.isEmpty()) major = QStringLiteral("140");   // 아무것도 못 읽었을 때의 보수적 기본값
        qInfo().noquote() << "[UA] 요청에 쓸 User-Agent — Chrome" << major;
        // Chrome 은 macOS 판을 10_15_7 로 고정해 보낸다(UA 고정 정책). 그대로 맞춘다.
        return QStringLiteral(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/%1.0.0.0 Safari/537.36").arg(major);
    }();
    return ua;
}

// ★ 진짜 Chrome 은 UA 와 함께 늘 이 힌트들을 보낸다. 우리는 UA 만 흉내 내고 이것들을 빼먹었다.
//   실측(2026-09-20): 그 상태로 인스타 웹 API 를 부르면 JSON 대신 21KB HTML + 429 가 온다 —
//   로그인·확인 화면이 아니라(그 낱말이 하나도 없었다) '브라우저가 아닌 것' 으로 본 응답이다.
//   판 번호는 UA 와 반드시 같아야 한다. 어긋나면 그 자체가 봇 표식이 된다.
QMap<QString, QString> browserClientHints()
{
    const QString ua = browserUserAgent();
    QString major = QStringLiteral("140");
    {
        static const QRegularExpression re("Chrome/(\\d+)\\.");
        const auto m = re.match(ua);
        if (m.hasMatch()) major = m.captured(1);
    }
    QMap<QString, QString> h;
    h["sec-ch-ua"] = QString("\"Chromium\";v=\"%1\", \"Google Chrome\";v=\"%1\", \"Not=A?Brand\";v=\"24\"").arg(major);
    h["sec-ch-ua-mobile"] = "?0";
    h["sec-ch-ua-platform"] = "\"macOS\"";
    h["Sec-Fetch-Site"] = "same-origin";
    h["Sec-Fetch-Mode"] = "cors";
    h["Sec-Fetch-Dest"] = "empty";
    h["Accept-Language"] = "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7";
    return h;
}

bool writeFileAtomic(const QString &path, const QByteArray &bytes, QString *err)
{
    QDir().mkpath(QFileInfo(path).absolutePath());
    QSaveFile f(path);
    if (!f.open(QIODevice::WriteOnly)) {
        if (err) *err = f.errorString();
        return false;
    }
    // ★ write 의 반환값을 본다. 디스크가 꽉 차면 open 은 성공하고 write 만 모자라게
    //   쓰는데, 예전 코드는 그것을 무시했다 → 반쪽짜리 설정이 조용히 남았다.
    if (f.write(bytes) != bytes.size()) {
        if (err) *err = QStringLiteral("쓴 크기가 모자랍니다(디스크 공간?)");
        f.cancelWriting();
        return false;
    }
    if (!f.commit()) {                 // 여기서야 실제 파일이 갈아 끼워진다
        if (err) *err = f.errorString();
        return false;
    }
    return true;
}

bool setApiOverride(const QString &key, const QString &value)
{
    const QString p = apiOverridesPath();
    QDir().mkpath(QFileInfo(p).absolutePath());

    QJsonObject o;
    { QFile f(p);
      if (f.open(QIODevice::ReadOnly)) {
          const QJsonDocument d = QJsonDocument::fromJson(f.readAll()); f.close();
          if (d.isObject()) o = d.object();
      } }

    if (value.isEmpty()) o.remove(key);      // 빈 값 = 기본값으로 되돌리기
    else                 o[key] = value;

    QFile f(p);
    if (!writeFileAtomic(p, QJsonDocument(o).toJson(QJsonDocument::Indented))) return false;
    return true;
}

QString apiOverridesJson()
{
    return QString::fromUtf8(QJsonDocument(loadApiOverrides()).toJson(QJsonDocument::Indented));
}

bool isDirWritable(const QString &dir)
{
    if (dir.isEmpty() || !QFileInfo::exists(dir)) return false;
    QFile probe(dir + "/.kamera_write_test");
    if (!probe.open(QIODevice::WriteOnly)) return false;
    probe.write("1"); probe.close(); probe.remove();
    return true;
}

QString appBundlePath()
{
#ifdef Q_OS_MACOS
    // <...>/Chernobyl.app/Contents/MacOS  →  <...>/Chernobyl.app
    QDir d(QCoreApplication::applicationDirPath());
    if (!d.cdUp()) return QString();          // Contents
    if (!d.cdUp()) return QString();          // *.app
    const QString p = d.absolutePath();
    return p.endsWith(".app") ? p : QString();
#else
    return QString();
#endif
}

// 번들 안에 파일을 쓴 뒤 봉인을 복구한다. 실패하면 false + 사유.
static QAtomicInt g_resealInFlight(0);
bool resealInFlight() { return g_resealInFlight.loadAcquire() != 0; }

static std::atomic<bool> g_appQuitting{false};
void markAppQuitting() { g_appQuitting.store(true, std::memory_order_release); }
bool appQuitting() { return g_appQuitting.load(std::memory_order_acquire); }

int capturePortBase()
{
    bool ok = false;
    const int v = qEnvironmentVariableIntValue("HANISHIKI_CAPTURE_PORT", &ok);
    return (ok && v >= 1024 && v <= 65000) ? v : 9223;
}

QList<qint64> captureChromePids(const QString &profileDir, bool prefix)
{
    QList<qint64> out;
#ifndef Q_OS_WIN
    if (profileDir.isEmpty()) return out;
    // pkill/pgrep -f 는 정규식이라 경로의 공백·괄호를 다루기 어렵다 — ps 를 한 번 읽어 글자 그대로 비교한다.
    QProcess ps;
    ps.start("/bin/ps", {"-axww", "-o", "pid=,command="});
    if (!ps.waitForFinished(3000)) { ps.kill(); ps.waitForFinished(1000); return out; }
    const QString key = QStringLiteral("--user-data-dir=") + profileDir;
    const qint64 self = QCoreApplication::applicationPid();
    const QStringList lines = QString::fromUtf8(ps.readAllStandardOutput()).split('\n', Qt::SkipEmptyParts);
    for (const QString &raw : lines) {
        const QString line = raw.trimmed();
        const int sp = line.indexOf(QLatin1Char(' '));
        if (sp <= 0) continue;
        const qint64 pid = line.left(sp).toLongLong();
        if (pid <= 0 || pid == self) continue;
        const QString cmd = line.mid(sp + 1);
        const int at = cmd.indexOf(key);
        if (at < 0) continue;
        const int end = at + key.size();
        // 경로가 거기서 끝나야 한다(다음 글자가 빈칸이거나 끝). prefix 면 트랙·PEN 프로필(…_<이름>)도.
        if (end < cmd.size()) {
            const QChar c = cmd.at(end);
            if (c != QLatin1Char(' ') && !(prefix && c == QLatin1Char('_'))) continue;
        }
        out << pid;
    }
#else
    Q_UNUSED(profileDir); Q_UNUSED(prefix);
#endif
    return out;
}

int killCaptureChromes(const QString &profileDir, bool prefix)
{
#ifndef Q_OS_WIN
    const QList<qint64> found = captureChromePids(profileDir, prefix);
    if (found.isEmpty()) return 0;
    for (qint64 pid : found) ::kill(static_cast<pid_t>(pid), SIGTERM);
    QThread::msleep(300);                                    // 얌전히 끝날 틈
    for (qint64 pid : captureChromePids(profileDir, prefix)) ::kill(static_cast<pid_t>(pid), SIGKILL);
    return found.size();
#else
    Q_UNUSED(profileDir); Q_UNUSED(prefix);
    return 0;
#endif
}

QList<qint64> orphanedCaptureChromePids(const QString &appSupportRoot)
{
    QList<qint64> out;
#ifndef Q_OS_WIN
    if (appSupportRoot.isEmpty()) return out;
    const QString root = QDir::cleanPath(appSupportRoot) + QLatin1Char('/');
    QProcess ps;
    ps.start("/bin/ps", {"-axww", "-o", "pid=,command="});
    if (!ps.waitForFinished(3000)) { ps.kill(); ps.waitForFinished(1000); return out; }
    const QString key = QStringLiteral("--user-data-dir=");
    const QString mark = QStringLiteral("/chrome_capture_profile");
    const qint64 self = QCoreApplication::applicationPid();
    const QStringList lines = QString::fromUtf8(ps.readAllStandardOutput()).split('\n', Qt::SkipEmptyParts);
    for (const QString &raw : lines) {
        const QString line = raw.trimmed();
        const int sp = line.indexOf(QLatin1Char(' '));
        if (sp <= 0) continue;
        const qint64 pid = line.left(sp).toLongLong();
        if (pid <= 0 || pid == self) continue;
        const QString cmd = line.mid(sp + 1);
        const int at = cmd.indexOf(key);
        if (at < 0) continue;
        const int vs = at + key.size();
        const int mk = cmd.indexOf(mark, vs);
        if (mk < 0) continue;
        // 경로가 …/chrome_capture_profile 또는 …/chrome_capture_profile_<이름> 에서 끝나야 한다(경로엔 빈칸이 있을 수 있다)
        int end = mk + mark.size();
        if (end < cmd.size() && cmd.at(end) == QLatin1Char('_'))
            while (end < cmd.size() && cmd.at(end) != QLatin1Char(' ') && cmd.at(end) != QLatin1Char('/')) ++end;
        if (end < cmd.size() && cmd.at(end) != QLatin1Char(' ')) continue;
        if (!cmd.mid(vs, end - vs).startsWith(root)) continue;        // 이 홈의 Application Support 밖(격리 사본 등)은 두고
        if (QFileInfo::exists(cmd.mid(vs, mk - vs))) continue;        // 데이터 폴더가 살아 있으면 고아가 아니다
        out << pid;
    }
#else
    Q_UNUSED(appSupportRoot);
#endif
    return out;
}

int killOrphanedCaptureChromes(const QString &appSupportRoot)
{
#ifndef Q_OS_WIN
    const QList<qint64> found = orphanedCaptureChromePids(appSupportRoot);
    if (found.isEmpty()) return 0;
    for (qint64 pid : found) ::kill(static_cast<pid_t>(pid), SIGTERM);
    QThread::msleep(300);
    for (qint64 pid : orphanedCaptureChromePids(appSupportRoot)) ::kill(static_cast<pid_t>(pid), SIGKILL);
    return found.size();
#else
    Q_UNUSED(appSupportRoot);
    return 0;
#endif
}

SealState checkAppSeal(QString *detail)
{
#ifdef Q_OS_MACOS
    const QString app = appBundlePath();
    if (app.isEmpty()) return SealState::NotBundle;
    auto verify = [&app](bool strict, QString *errOut) {
        QProcess vf;
        QStringList args{QStringLiteral("--verify"), QStringLiteral("--deep")};
        if (strict) args << QStringLiteral("--strict");
        args << app;
        vf.start(QStringLiteral("/usr/bin/codesign"), args);
        if (!vf.waitForFinished(900000)) { vf.kill(); vf.waitForFinished(3000); }
        if (errOut) *errOut = QString::fromUtf8(vf.readAllStandardError());
        return vf.exitStatus() == QProcess::NormalExit && vf.exitCode() == 0;
    };
    QString e;
    if (verify(true, &e)) return SealState::Ok;
    if (e.contains(QLatin1String("detritus"))) {
        // 지울 수 있는 표시는 지운다 — 확장 속성만 지우고 파일 내용은 건드리지 않는다.
        //   (없는 파일마다 'No such xattr' 를 찍으므로 출력은 버린다)
        for (const char *attr : {"com.apple.FinderInfo", "com.apple.ResourceFork"}) {
            QProcess x;
            x.setStandardOutputFile(QProcess::nullDevice());
            x.setStandardErrorFile(QProcess::nullDevice());
            x.start(QStringLiteral("/usr/bin/xattr"), {QStringLiteral("-rd"), QString::fromLatin1(attr), app});
            if (!x.waitForFinished(120000)) { x.kill(); x.waitForFinished(3000); }
        }
        if (verify(true, &e)) return SealState::Ok;
        QString loose;
        if (e.contains(QLatin1String("detritus")) && verify(false, &loose)) {
            if (detail) *detail = e.left(300);
            return SealState::OkFinderDetritus;
        }
    }
    if (detail) *detail = e.left(300);
    return SealState::Broken;
#else
    Q_UNUSED(detail);
    return SealState::NotBundle;
#endif
}

bool resealAppBundle(QString *err)
{
#ifdef Q_OS_MACOS
    const QString app = appBundlePath();
    if (app.isEmpty()) { if (err) *err = "앱 번들이 아님(개발 실행)"; return true; }  // 번들 아니면 서명 무관

    // 파이썬 바이트코드 캐시는 서명 후에도 계속 생겨 봉인을 깨뜨린다 → 서명 전에 제거.
    {
        QDirIterator it(app + "/Contents/Resources", QStringList() << "__pycache__",
                        QDir::Dirs | QDir::NoDotAndDotDot, QDirIterator::Subdirectories);
        QStringList caches;
        while (it.hasNext()) caches << it.next();
        for (const QString &c : caches) QDir(c).removeRecursively();
    }

    // ★ 번들에 동봉한 codesign_app.sh 로 재서명한다.
    //   빌드가 쓰는 바로 그 스크립트다 — inside-out 으로 컴포넌트부터 서명하고
    //   마지막에 --deep --strict 로 검증한다. 인증서 선택(Developer ID → Apple
    //   Development → ad-hoc)과 entitlements 처리도 그 안에 이미 들어 있다.
    //
    //   예전엔 여기서 `codesign -f -s <id> --deep` 로 직접 서명했다. 동작은 했지만
    //   빌드는 --deep 서명을 일부러 피하는데(애플도 배포용이 아니라고 한다) 런타임만
    //   다른 방식을 쓰고 있었다. 두 갈래로 두면 언젠가 결과가 갈린다.
    const QString signer = bundledToolsDir() + "/codesign_app.sh";
    if (!QFile::exists(signer)) {
        if (err) *err = QString("재서명 도구가 번들에 없습니다: %1").arg(signer);
        return false;
    }

    // ★ 재서명은 한 번에 하나만. 같은 번들에 codesign 두 개가 동시에 붙으면
    //   서로의 중간 결과를 덮어써서 번들이 확실히 망가진다. 앱을 두 개 띄우거나,
    //   앞선 재서명이 아직 끝나지 않았는데 또 시작하는 경우가 실제로 있다.
    //   잠금은 번들 밖(임시 폴더)에 둔다 — 번들 안에 파일을 만들면 그것이 또 봉인을 깬다.
    QLockFile lock(QStandardPaths::writableLocation(QStandardPaths::TempLocation)
                   + "/hanishiki_reseal.lock");
    lock.setStaleLockTime(30 * 60 * 1000);      // 30분이면 죽은 잠금으로 본다
    if (!lock.tryLock(0)) {
        if (err) *err = "다른 재서명이 이미 진행 중입니다 — 그것이 끝나기를 기다리십시오.";
        return false;
    }

    // 종료 처리가 이 구간만은 기다려 준다(서명 도중에 잘리면 번들이 무효로 남는다).
    struct InFlight {
        InFlight()  { g_resealInFlight.storeRelease(1); }
        ~InFlight() { g_resealInFlight.storeRelease(0); }
    } _inFlight;

    QProcess cs;
    cs.start("/bin/bash", {signer, app});
    if (!cs.waitForStarted(30000)) {            // 시간 초과와 가른다 — 띄우지도 못한 것을 '시간 초과' 로 적었다
        if (err) *err = "재서명 도구를 띄우지 못했습니다: " + cs.errorString();
        return false;
    }
    if (!cs.waitForFinished(1800000)) {         // 번들이 크면(모델 포함) 수 분 걸린다
        cs.kill(); cs.waitForFinished(3000);
        if (err) *err = "재서명 시간 초과";
        return false;
    }
    if (cs.exitCode() == 4) {
        // codesign_app.sh: Xcode 명령줄 도구가 없거나 깨졌다(큰 macOS 업데이트 뒤에 흔하다) — 서명할 수 없다. 까닭과 할 일을 그대로.
        if (err) *err = QStringLiteral("Xcode 명령줄 도구가 없거나 macOS 업데이트로 깨졌습니다 — 터미널에서 'xcode-select --install' 을 한 뒤 다시 켜십시오");
        return false;
    }
    if (cs.exitCode() == 3) {
        // codesign_app.sh: 쓸 수 있는 서명 인증서가 없다(만료 · 이 맥에 없음 — 인텔판은 늘 빌드한 맥이 아닌 맥에서 돈다). 서명을
        //   하나도 하지 않고 끝났으니 아래의 두 번째 --deep 검사(Finder 표시 갈래)는 할 까닭이 없다 — 느린 맥에서 1분을 아낀다.
        //   스크립트가 표준 출력에 적은 까닭을 그대로 넘긴다(SelfRepair 가 '쓸 수 있는 서명 인증서가 없습니다' 로 가른다).
        if (err) *err = QString::fromUtf8(cs.readAllStandardOutput()).right(400);
        return false;
    }
    if (cs.exitCode() != 0) {
        // ★ 스크립트는 마지막에 엄격 검사를 한다. iCloud 폴더의 앱은 서명은 다 됐어도 앱 폴더의
        //   Finder 표시 때문에 거기서만 걸린다(checkAppSeal 설명) — 그것이면 서명은 된 것이다.
        if (checkAppSeal() == SealState::OkFinderDetritus) return true;
        // 스크립트가 실패 사유를 표준출력에도 적는다(개별 서명 실패 목록 등).
        const QString out = QString::fromUtf8(cs.readAllStandardOutput()).right(400);
        const QString e   = QString::fromUtf8(cs.readAllStandardError()).left(300);
        // 표준 오류에 잡음이 있어도 스크립트가 표준 출력에 적은 까닭(인증서 없음 등)을 잃지 않게 둘 다 넘긴다
        if (err) *err = e.isEmpty() ? out : (e + QLatin1Char('\n') + out);
        return false;
    }

    QString why;
    if (checkAppSeal(&why) == SealState::Broken) {
        if (err) *err = "재서명 후 검증 실패: " + why;
        return false;
    }
    return true;
#else
    Q_UNUSED(err);
    return true;   // 서명 봉인 없음(Windows/Linux) — 앱 내부 수정이 그대로 안전
#endif
}

// ═════════════════════════════════════════════════════════════════════════
// yt-dlp 자동 업데이트 — 사용자 폴더 우선, GitHub 죽어도 번들 fallback
// ═════════════════════════════════════════════════════════════════════════
QString userToolsDir()
{
    QString p = QStandardPaths::writableLocation(QStandardPaths::AppDataLocation) + "/tools";
    QDir().mkpath(p);
    return p;
}

// 번들 yt-dlp 위치 탐색 — MacOS/ 또는 Resources/tools/
static QString findBundledYtDlp()
{
    QStringList paths;
#ifdef Q_OS_MACOS
    paths << QCoreApplication::applicationDirPath() + "/yt-dlp";  // Contents/MacOS/yt-dlp
    paths << bundledToolsDir() + "/yt-dlp";                        // Contents/Resources/tools/yt-dlp
#else
    // ★ Windows 배포본은 .exe 도구를 exe 루트에 둔다(워크플로 Deploy 참고).
    //   예전엔 tools/ 하위만 봐서 번들 yt-dlp 를 못 찾았다.
    paths << QCoreApplication::applicationDirPath() + "/yt-dlp.exe";
    paths << bundledToolsDir() + "/yt-dlp.exe";
    paths << bundledToolsDir() + "/yt-dlp";
#endif
    for (const QString &p : paths) {
        if (QFile::exists(p)) return p;
    }
    return QString();
}

// 사용자 폴더의 yt-dlp 경로 — 읽는 쪽(ytDlpExecutable)과 쓰는 쪽(ensureYtDlpReady)이
// 갈라지지 않도록 한 곳에서만 만든다. Windows 는 확장자가 없으면 실행 파일이 아니다.
static QString userYtDlpPath()
{
#ifdef Q_OS_WIN
    return userToolsDir() + "/yt-dlp.exe";
#else
    return userToolsDir() + "/yt-dlp";
#endif
}

QString ytDlpExecutable()
{
    // 1) 사용자 폴더 (자동 업데이트된 최신본)
    //   ★ Windows 는 확장자가 있어야 실행 파일로 인식된다. 예전엔 확장자 없는 이름만 봐서
    //     자동 업데이트본이 있어도 항상 무시되고, ensureYtDlpReady 의 복사본도 못 쓰였다.
    QString userBin = userYtDlpPath();
    if (QFile::exists(userBin)) {
        QFileInfo fi(userBin);
        if (fi.size() > 1000000 && fi.isExecutable()) return userBin;
    }
    // 2) 번들 (시작 시 자동으로 사용자 폴더에 복사됨, fallback)
    QString bundled = findBundledYtDlp();
    if (!bundled.isEmpty()) return bundled;
    // 3) system fallback
    return "yt-dlp";
}

// ensureYtDlpReady(autoUpdate):
//   1) 사용자 폴더에 yt-dlp 없으면 번들 복사 (앱이 검증한 버전 — 안전)
//   2) autoUpdate=true 면 yt-dlp --update-to stable (사용자 명시 ON 시만)
//   3) 검증: 업데이트 후 `--version` 호출. 비정상 출력이면 파일 삭제 + 번들 fallback.
//   4) GitHub 죽거나 변조되어도 → 번들 yt-dlp 항상 작동 보장.
void ensureYtDlpReady(bool autoUpdate)
{
    // ★ 읽는 쪽과 반드시 같은 경로여야 한다. 여기만 확장자 없이 저장하던 탓에 Windows 에서는
    //   번들본이 tools/yt-dlp (실행 불가) 로 복사되고, ytDlpExecutable 은 tools/yt-dlp.exe 를
    //   찾다 못 찾아 늘 번들로 폴백했다 — 자동 업데이트본은 한 번도 쓰이지 못했다.
    QString userBin = userYtDlpPath();
    QString bundled = findBundledYtDlp();

#ifdef Q_OS_WIN
    // 확장자 없이 저장되던 시절의 잔재 제거 — 실행되지 않으면서 18MB 를 차지한다.
    QFile::remove(userToolsDir() + "/yt-dlp");
#endif

    // 1) 사용자 폴더에 yt-dlp 없거나 너무 작으면 번들 복사 (앱과 함께 출하된 검증된 버전)
    // ★ 번들이 1MB 도 안 되는 '껍데기'(맥: python -m yt_dlp 로 넘기는 셸 스크립트)면 복사하지 않는다.
    //   읽는 쪽(ytDlpExecutable)은 1MB 미만 사본을 쓰지 않으니 복사해 봐야 쓰이지 않고,
    //   이 껍데기는 번들 옆에서만 제 파이썬을 찾는다 — 데이터 폴더로 옮기면 시스템 파이썬(3.9)으로
    //   떨어져 "unsupported version of Python" 으로 죽는다(실측 2026-09-19). 자가진단은 그 사본을 집어
    //   yt-dlp 를 '건너뜀' 으로 적었다. 이미 생긴 작은 사본도 치운다.
    if (!bundled.isEmpty() && QFileInfo(bundled).size() < 1000000) {
        if (QFile::exists(userBin) && QFileInfo(userBin).size() < 1000000) QFile::remove(userBin);
        if (!autoUpdate) return;
    }
    bool needCopy = !QFile::exists(userBin) || QFileInfo(userBin).size() < 1000000;
    if (needCopy && !bundled.isEmpty() && QFileInfo(bundled).size() >= 1000000) {
        QFile::remove(userBin);
        if (QFile::copy(bundled, userBin)) {
            QFile::setPermissions(userBin,
                QFileDevice::ReadOwner | QFileDevice::WriteOwner | QFileDevice::ExeOwner |
                QFileDevice::ReadGroup | QFileDevice::ExeGroup |
                QFileDevice::ReadOther | QFileDevice::ExeOther);
        }
    }

    if (!autoUpdate) return;   // 꺼 두면 확인조차 하지 않는다

    // ── 2) 새 판이 있는지 '확인만' 한다 ────────────────────────────────────
    //
    // ★ 예전엔 여기서 `yt-dlp --update-to stable` 을 불렀다. 그것은 이 앱에서
    //   구조적으로 절대 성공할 수 없는 호출이었다.
    //     · 번들 yt-dlp 는 단일 실행파일이 아니라 번들 파이썬의 패키지다.
    //       tools/yt-dlp 는 `python -m yt_dlp` 로 넘기는 1.3KB 셸 래퍼일 뿐이다.
    //     · 그래서 yt-dlp 의 자체 갱신기는 variant 를 unknown 으로 보고
    //       "manual build 나 패키지 관리자로 설치했으니 그쪽으로 갱신하라" 며 거부한다.
    //   그런데 그 뒤의 sanity check 는 `--version` 이 여전히 잘 나오니 통과했고,
    //   실패를 알리는 곳도 없었다. 결과: 장기지원의 핵심 장치가 몇 달 동안
    //   아무 일도 하지 않으면서 '정상' 으로 보였다.
    //
    // ★ 그러면 왜 여기서 바로 pip 로 올리지 않나.
    //   패키지가 앱 번들 안에 있어서, 올리는 순간 codesign 봉인이 깨진다.
    //   그러면 다음 기동 때 자동 재서명(1분 남짓)이 돌고, 그 동안 앱을 끄면
    //   번들이 무효로 남는다. 기동할 때마다 조용히 그 위험을 감수할 일이 아니다.
    //   → 확인은 자동으로, 적용은 사용자가 '모듈 업데이트' 를 눌러서.
    //     확인은 하루 한 번이면 충분하다.
    const QString stampPath =
        QStandardPaths::writableLocation(QStandardPaths::AppDataLocation) + "/ytdlp_check.stamp";
    {
        QFileInfo st(stampPath);
        if (st.exists() && st.lastModified().secsTo(QDateTime::currentDateTime()) < 24 * 3600)
            return;                     // 오늘 이미 확인했다
    }

    const QString python = bundledPythonPath();
    if (python.isEmpty() || !QFile::exists(python)) return;

    QProcess *p = new QProcess();
    p->setProcessEnvironment(bundledProcessEnv());
    p->setProgram(python);
    // --dry-run 이라 아무것도 설치하지 않는다. 봉인도 그대로다.
    p->setArguments({"-m", "pip", "install", "--upgrade", "--no-input",
                     "--dry-run", "--quiet", "--report", "-", "yt-dlp"});
    QObject::connect(p, QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished),
        p, [p, stampPath](int, QProcess::ExitStatus) {
            const QString out = QString::fromUtf8(p->readAllStandardOutput());
            // 올릴 것이 있으면 리포트에 yt-dlp 가 '설치 대상' 으로 들어온다.
            static const QRegularExpression verRe(R"RX("name":\s*"yt[-_]dlp".*?"version":\s*"([^"]+)")RX",
                                                  QRegularExpression::DotMatchesEverythingOption);
            const auto m = verRe.match(out);
            if (m.hasMatch()) {
                qInfo().noquote()
                    << QString("[yt-dlp] 새 판이 있습니다: %1 — 설정 → '모듈 업데이트' 를 누르면 올라갑니다.")
                           .arg(m.captured(1));
            }
            QFile stamp(stampPath);
            if (stamp.open(QIODevice::WriteOnly | QIODevice::Text)) { stamp.write("ok"); stamp.close(); }
            p->deleteLater();
        });
    p->start();
    QTimer::singleShot(300000, p, [p]() {
        if (p->state() != QProcess::NotRunning) { p->kill(); p->deleteLater(); }
    });
}

QStringList pythonCandidates()
{
    QStringList list;
    QString bundled = bundledPythonPath();
    if (QFile::exists(bundled)) {
        list << bundled;
    }
#ifdef Q_OS_WIN
    list << "python" << "python3";
#else
#if defined(__x86_64__)
    // ★ 인텔 맥의 Homebrew 는 /usr/local 이다(/opt/homebrew 는 애플 실리콘 자리) — 번들 파이썬이 없을 때의 폴백만.
    list << "/usr/local/bin/python3.14" << "/usr/local/bin/python3";
#endif
    list << "/opt/homebrew/bin/python3.14" << "/opt/homebrew/bin/python3" << "python3";
#endif
    return list;
}

// ★ 번들된 requirements.txt 를 읽어 설치할 패키지 목록을 만든다.
//   목록을 코드에 박아 두면 requirements.txt 와 갈라지고, 실제로 갈라져 있었다
//   (browser_cookie3·cryptography 누락 → Python 업그레이드 후 쿠키 추출이 조용히 죽음).
//   버전 고정(==)도 그대로 살려 넘긴다 — 고정해 둔 취지가 업그레이드 때 무너지지 않게.
//   파일을 못 찾으면 빈 목록이 아니라 최소 필수 목록을 돌려준다(전부 실패보다 낫다).
QStringList bundledRequirements(bool stripPins)
{
    // 'pkg[extra]==1.2.3 ; marker' → 'pkg[extra]'
    auto nameOnly = [](const QString &line) {
        static const QRegularExpression re(R"(^([A-Za-z0-9._\-]+(?:\[[^\]]+\])?))");
        const auto m = re.match(line);
        return m.hasMatch() ? m.captured(1) : line;
    };
    QStringList out;
    QStringList cands;
    cands << bundledResourcesDir() + "/requirements.txt"
          << QCoreApplication::applicationDirPath() + "/requirements.txt"
          << QCoreApplication::applicationDirPath() + "/../requirements.txt";
    for (const QString &c : cands) {
        QFile f(c);
        if (!f.exists() || !f.open(QIODevice::ReadOnly | QIODevice::Text)) continue;
        while (!f.atEnd()) {
            QString line = QString::fromUtf8(f.readLine()).trimmed();
            if (line.isEmpty() || line.startsWith('#')) continue;
            // ★ 한 꾸러미가 환경 표지로 두 줄일 수 있다(cryptography — 인텔 맥은 48, 그 밖은 50).
            //   고정을 떼면 같은 이름이 둘이 되니 한 번만 넣는다. 고정본 쪽은 두 줄 그대로 — 표지는 pip 가 가린다.
            const QString item = stripPins ? nameOnly(line) : line;
            if (stripPins && out.contains(item, Qt::CaseInsensitive)) continue;
            out << item;
        }
        f.close();
        if (!out.isEmpty()) {
            qDebug() << "[Common] requirements:" << c << out.size() << "packages";
            return out;
        }
    }
    qWarning() << "[Common] requirements.txt 를 찾지 못했습니다 — 최소 목록으로 진행";
    return {"twikit", "httpx", "atproto", "openpyxl", "Pillow", 
            "beautifulsoup4", "websockets", "lxml", "m3u8", "yt-dlp",
            "browser_cookie3", "cryptography"};
}

// 사용자 쪽 꾸러미 덧씌우기 폴더.
//   ★ 왜 번들을 직접 안 고치나.
//     번들 python_env 에 pip 로 설치하면 codesign 봉인이 깨진다("a sealed resource is
//     missing or invalid"). 그러면 앱이 스스로 재서명해야 하고, 그 과정이 실패하면
//     앱 자체가 안 뜬다. 갱신하려다 앱을 못 쓰게 되는 것은 갱신을 안 하느니만 못하다.
//   → 쓰기 가능한 곳에 새 판을 깔고 PYTHONPATH 로 '먼저' 읽게 한다. 번들은 손대지
//     않으므로 봉인이 유지되고, 덧씌운 것을 지우면 즉시 원래 판으로 돌아온다.
bool machoRunsOnThisBuild(const QString &path)
{
#if defined(Q_OS_MACOS) && defined(__x86_64__)
    // ★ 인텔판만 본다. 자료 폴더는 두 판이 같아서 애플 실리콘 맥의 llm/ (arm64 엔진)이 그대로 따라오는데, 파일이 있다는
    //   것만 보면 자가진단은 '[OK] AI 엔진' 이라 하고 켜면 'Bad CPU type' 으로 못 띄웠다(검토 r58). 머리만 읽는다.
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly)) return true;
    const QByteArray h = f.read(8 + 32 * 8);
    if (h.size() < 8) return true;
    const auto le32 = [&](int o) { return quint32(uchar(h[o])) | quint32(uchar(h[o + 1])) << 8
                                          | quint32(uchar(h[o + 2])) << 16 | quint32(uchar(h[o + 3])) << 24; };
    const auto be32 = [&](int o) { return quint32(uchar(h[o])) << 24 | quint32(uchar(h[o + 1])) << 16
                                          | quint32(uchar(h[o + 2])) << 8 | quint32(uchar(h[o + 3])); };
    constexpr quint32 CPU_X86_64 = 0x01000007;
    const quint32 magicLE = le32(0);
    if (magicLE == 0xfeedfacfu || magicLE == 0xfeedfaceu)      // 얇은 Mach-O(우리 맥은 리틀 엔디언)
        return le32(4) == CPU_X86_64;
    const quint32 magicBE = be32(0);
    if (magicBE == 0xcafebabeu || magicBE == 0xcafebabfu) {    // 뚱뚱한(universal) — fat_arch 20바이트 · fat_arch_64 32바이트
        const int step = (magicBE == 0xcafebabfu) ? 32 : 20;
        const quint32 n = be32(4);
        if (n == 0 || n > 32) return true;                      // Java .class 도 cafebabe 다 — 이상하면 막지 않는다
        for (quint32 i = 0; i < n; ++i) {
            const int o = 8 + int(i) * step;
            if (o + 4 > h.size()) return true;
            if (be32(o) == CPU_X86_64) return true;
        }
        return false;
    }
    return true;
#else
    Q_UNUSED(path);
    return true;
#endif
}

QString userPyOverlayDir()
{
    // ★ 인텔판은 따로 둔다(pypkgs_x86_64). 자료 폴더는 두 판이 같아서('데이터 백업·복원.command' 로 애플 실리콘 맥의 자료를
    //   옮겨 오면) arm64 전용으로 컴파일된 모듈(pydantic_core · _cffi_backend · lz4 · cryptography 50 …)이 PYTHONPATH 맨 앞에
    //   서서 번들의 x86_64 모듈을 가렸다 — atproto · browser_cookie3 가 'incompatible architecture' 로 죽고, 오프라인이면
    //   새로 맞추기(refreshOverlayForNewBuild)도 미뤄진다(검토 2026-12). 판마다 폴더가 다르면 네트워크 없이 바로 옳다.
    //   애플 실리콘판은 예전 이름 그대로다.
#if defined(Q_OS_MACOS) && defined(__x86_64__)
    const QString d = QStandardPaths::writableLocation(QStandardPaths::AppDataLocation)
                      + "/pypkgs_x86_64";
#else
    const QString d = QStandardPaths::writableLocation(QStandardPaths::AppDataLocation)
                      + "/pypkgs";
#endif
    QDir().mkpath(d);
    return d;
}

// pid 로만 끊는다. QProcess 객체는 손대지 않는다 — 남의 스레드 것일 수 있다.
void killProcessByPid(qint64 pid)
{
    if (pid <= 0) return;
#ifdef Q_OS_WIN
    // /T 는 자식까지. 파이썬 데몬이 또 무언가를 띄웠을 수 있다.
    QProcess::execute("taskkill", {"/PID", QString::number(pid), "/F", "/T"});
#else
    // 맥도 자식까지 — 데몬이 띄운 ffmpeg 가 고아로 남아 중지한 뒤에도 영상을 끝까지 받았다(검토)
    QProcess::execute("/usr/bin/pkill", {"-TERM", "-P", QString::number(pid)});
    ::kill(static_cast<pid_t>(pid), SIGKILL);
#endif
}

// 자격증명은 값 대신 모양만 남긴다. 위 헤더의 설명 참고.
QString maskSecret(const QString &value, const QString &who)
{
    const QString name = who.isEmpty() ? QStringLiteral("값") : who;
    if (value.isEmpty())
        return QStringLiteral("%1: (없음)").arg(name);
    return QStringLiteral("%1: 있음 (%2자, 가려짐)").arg(name).arg(value.length());
}

#if defined(Q_OS_MACOS) && defined(__x86_64__)
// ★ 인텔판(x86_64) pip 제약 파일 — PIP_CONSTRAINT 로 넘긴다.
//   cryptography 49 부터는 macOS x86_64 휠이 없다. 갱신은 판 고정을 떼고 '최신' 을 달라고 하므로(모듈 업데이트 ·
//   켤 때 갱신), 제약이 없으면 pip 가 50 의 소스를 받아 Rust 로 빌드하려다 실패하고 매번 '받지 못했습니다' 가 남는다.
//   의존으로 끌려오는 경우(atproto · browser_cookie3 등)도 같은 제약을 받게 명령줄이 아니라 환경으로 건다.
//   ★ 경로가 아니라 file:// 주소로 넘긴다 — pip 는 이 환경 변수를 공백으로 쪼갠다("Application Support" 가 둘로 갈려
//     '제약 파일을 못 연다' 로 모든 설치가 실패한다 · 시험으로 확인). 주소는 공백을 %20 으로 담는다.
//   애플 실리콘판에는 이 코드가 없다(동작 그대로).
static QString pipConstraintUrl()
{
    // ★ 경로 · 주소만 한 번 정하고, 파일은 부를 때마다 있는지 본다(검토 L5).
    //   주소를 통째로 묶어 두면 앱이 켜진 사이 파일이 지워졌을 때(데이터 폴더 정리 · 복원) 모든 pip 가
    //   'Could not open requirements file' 로 끝까지 실패한다. 없으면 다시 쓰고, 그것도 안 되면 빈 값(제약 없이).
    static const QString path = []() -> QString {
        const QString dir = QStandardPaths::writableLocation(QStandardPaths::AppDataLocation);
        return dir.isEmpty() ? QString() : dir + QStringLiteral("/pip_constraints_x86_64.txt");
    }();
    if (path.isEmpty()) return QString();
    static const QString url = QUrl::fromLocalFile(path).toString(QUrl::FullyEncoded);
    static const QByteArray body =
        "# Hanishiki (Intel/x86_64) - app-written; rewritten on start\n"
        "# cryptography 49+ ships no macOS x86_64 wheel\n"
        "cryptography<49\n";
    static QMutex mu;                  // 여러 뒷일 스레드가 동시에 부를 수 있다
    static bool checked = false;       // 내용 비교는 처음 한 번만(그 뒤로는 있는지만)
    QMutexLocker lk(&mu);
    if (checked && QFileInfo::exists(path)) return url;
    QFile f(path);
    const bool same = f.open(QIODevice::ReadOnly) && f.readAll() == body;
    f.close();
    if (!same && !writeFileAtomic(path, body)) {
        qWarning().noquote() << "[pip] 제약 파일을 쓰지 못함 — 제약 없이 진행";
        return QString();
    }
    checked = true;
    return url;
}
#endif

QProcessEnvironment bundledProcessEnv()
{
    QProcessEnvironment env = QProcessEnvironment::systemEnvironment();
    QString appDir = QCoreApplication::applicationDirPath();

    // ★ 번들 파이썬 스크립트도 앱과 같은 데이터 폴더를 쓰게 한다.
    //   스크립트가 경로를 스스로 지으면 앱 이름이 바뀔 때마다 갈라진다.
    //   실제로 twitter_daemon.py 는 최초 이름("~/Library/Application Support/カメラ")에
    //   멈춰 있어서, Miyo/ 밑도 아닌 곳에 캐시를 쌓고 있었다(앱을 지워도 남고
    //   백업·정리 도구도 못 본다).
    //
    // ★ 그런데 '이름' 만 넘기는 것으로는 부족했다. 스크립트가 그 이름으로 경로를
    //   다시 조립하는데, 조직 폴더(Miyo/)를 없앤 뒤로 그 조립식이 틀려졌다.
    //   실제로 캐시가 다시 Application Support/Miyo/<앱>/ 에 쌓이고 있었다.
    //   → 조립하지 말고 완성된 경로를 넘긴다. 앱이 실제로 쓰는 그 폴더다.
    // ★ 프록시를 켰으면 자식 프로세스도 전부 같은 길로 내보낸다.
    //   httpx(파이썬 데몬)·yt-dlp·rclone 은 모두 이 표준 환경변수를 읽는다.
    //   명령줄이 아니라 환경으로 주는 이유: 명령줄은 같은 기계의 아무 프로세스나
    //   ps 로 읽지만, 환경은 같은 사용자만 볼 수 있다.
    {
        // 번들 파이썬 경로 — 도구 껍데기(tools/yt-dlp 등)가 어디로 복사돼 불려도 이것을 먼저 쓴다.
        //   앱이 외장 디스크에 있으면 껍데기의 '/Applications 훑기' 가 번들을 못 찾았다.
        {
            const QString py = bundledPythonPath();
            if (!py.isEmpty() && QFileInfo(py).isExecutable()) env.insert("HANISHIKI_PYTHON", py);
        }
        // 파이썬 경로 — 앞에 있을수록 먼저 읽는다.
        //   덧씌운 꾸러미(새 모듈) > 고침 꾸러미 도우미 > 자가수리가 고친 도우미 > 번들 도우미.
        //   ★ 도우미가 옆 파일을 부른다(twitter_daemon→x_session, bluesky_daemon→exif_tags).
        //     도우미를 번들 밖(고침 꾸러미·자가수리 폴더)에서 돌리면 파이썬은 그 폴더만 먼저 보므로
        //     옆 파일을 못 찾았다. 번들 도우미 폴더까지 뒤에 붙여 둔다 — 쓰는 순서는 activeToolScriptPath 와 같다.
        {
            QStringList parts;
            const QString ov = userPyOverlayDir();
            if (QDir(ov).exists()) parts << ov;
            if (!hotfixTools().isEmpty() && QDir(hotfixToolsDir()).exists()) parts << hotfixToolsDir();
            if (QDir(scriptOverrideDir()).exists()) parts << scriptOverrideDir();
            parts << bundledToolsDir();
            const QString cur = env.value("PYTHONPATH");
            if (!cur.isEmpty()) parts << cur;
            env.insert("PYTHONPATH", parts.join(':'));
        }

        QString pu = proxyUrl();
        // ★ 출구가 있어야 하는데 주소를 못 얻었으면(HTTPS 중계기를 못 띄움) 닫힌 길을 준다.
        //   비워 두면 데몬·rclone·curl 이 이 컴퓨터의 회선으로 조용히 나간다.
        if (pu.isEmpty() && proxyEnabled()) pu = QStringLiteral("socks5://127.0.0.1:9");
        if (!pu.isEmpty()) {
            env.insert("ALL_PROXY",   pu);
            env.insert("all_proxy",   pu);
            env.insert("HTTP_PROXY",  pu);
            env.insert("HTTPS_PROXY", pu);
            env.insert("http_proxy",  pu);
            env.insert("https_proxy", pu);
            // 로컬 통신까지 프록시로 보내면 데몬 제어가 끊긴다.
            env.insert("NO_PROXY",    "127.0.0.1,localhost");
            env.insert("no_proxy",    "127.0.0.1,localhost");
        }
    }

    env.insert("HANISHIKI_DATA_DIR",
               QStandardPaths::writableLocation(QStandardPaths::AppDataLocation));
    env.insert("HANISHIKI_APP_NAME", QStringLiteral(APP_NAME_ASCII));
    env.insert("MIYO_APP_NAME", QStringLiteral(APP_NAME_ASCII));   // 옛 이름 — 아직 읽는 스크립트가 있을 수 있다

#ifdef Q_OS_WIN
    // Windows: add exe dir to PATH for bundled tools
    QString path = appDir + ";" + env.value("PATH");
    env.insert("PATH", path);
#else
    // macOS/Linux: add Frameworks dir to DYLD_LIBRARY_PATH, bundled + homebrew to PATH
    QString frameworksDir = appDir + "/../Frameworks";
    QString existing = env.value("DYLD_LIBRARY_PATH");
    env.insert("DYLD_LIBRARY_PATH", existing.isEmpty() ? frameworksDir : frameworksDir + ":" + existing);
    // ★ 번들 tools 도 PATH 에 — yt-dlp/rclone 이 여기 있다. 이게 빠져 있어서
    //   이름만으로 실행할 때 홈브루 것이 먼저 잡혔다(번들 우선 원칙 위반).
    QString extraPaths = appDir + ":" + bundledToolsDir() + ":/opt/homebrew/bin:/usr/local/bin";
    env.insert("PATH", extraPaths + ":" + env.value("PATH"));
#endif

    env.insert("PYTHONDONTWRITEBYTECODE", "1");
    // ★ pip 은 새 판이 소스(sdist)로만 나왔으면 휠이 있는 옛 판을 두고 소스를 컴파일하러 든다. 개발자 도구가 없는 맥
    //   (DMG 로 깐 Ventura 인텔 맥 등)에서는 그 clang 이 '도구 설치' 창을 띄우고 업데이트는 실패해 다음 날 또 그런다 —
    //   켤 때 꾸러미 갱신(updatePackagesIfDue)이 이 환경을 쓴다. 휠이 있는 판을 먼저 고르게 한다(검토 r58 · 두 판 모두).
    env.insert("PIP_PREFER_BINARY", "1");
#if defined(Q_OS_MACOS) && defined(__x86_64__)
    // ★ 인텔판: 앱이 부르는 pip(모듈 업데이트 · 켤 때 갱신 · 파이썬 교체 · 환경 복구)이 전부 이 환경을 쓴다 —
    //   여기 한 곳에 제약을 걸어 x86_64 휠이 없는 판(cryptography 49+)을 고르지 않게 한다(pipConstraintUrl 설명).
    if (const QString c = pipConstraintUrl(); !c.isEmpty()) env.insert("PIP_CONSTRAINT", c);
#endif
    return env;
}

// 이 경로가 놓일 디스크의 맨 위 — freeSpace 는 여기보다 위로 올라가 재지 않는다(다른 디스크를 재게 된다).
//   외장 디스크 · NAS 는 "/Volumes/<이름>", NAS 고르기(pickMountedVolume)가 내놓는 Mountain Duck · Cyberduck ·
//   CloudStorage 의 연결 폴더는 "<그 뿌리>/<연결>", 그 밖은 "/". p 는 정리된 절대 경로.
//   *mountCheck: 그 맨 위가 진짜 마운트 지점이어야 하는 곳(/Volumes · Mountain Duck 의 Volumes.noindex) — 디스크를 뺀
//   뒤 빈 폴더만 남으면 내장 디스크를 재게 되므로 뿌리를 본다. CloudStorage · Cyberduck Drive · ~/Mountain Duck 은
//   File Provider 일 수 있어(따로 마운트가 없다) 올라가는 것만 막는다.
static QString volumeTopOf(const QString &p, bool *mountCheck)
{
    *mountCheck = false;
    auto under = [&p](const QString &root) -> QString {   // <root>/<연결> — 없으면 빈 것
        if (!p.startsWith(root + QLatin1Char('/'), Qt::CaseInsensitive)) return QString();
        const int s = p.indexOf(QLatin1Char('/'), root.size() + 1);
        return s < 0 ? p : p.left(s);
    };
    if (p.startsWith(QLatin1String("/Volumes/"), Qt::CaseInsensitive)) {
        *mountCheck = true;
        return under(QStringLiteral("/Volumes"));
    }
    const QString home = QDir::homePath();
    const QString noindex = home + QStringLiteral("/Library/Containers/io.mountainduck/Data/Library/Application Support/Mountain Duck/Volumes.noindex");
    QString t = under(noindex);
    if (!t.isEmpty()) { *mountCheck = true; return t; }
    for (const QString &root : {home + QStringLiteral("/Mountain Duck"),
                                home + QStringLiteral("/Library/Group Containers/G69SCX94XU.duck/Library/Application Support/Cyberduck/Drive"),
                                home + QStringLiteral("/Library/CloudStorage")}) {
        t = under(root);
        if (!t.isEmpty()) return t;
    }
    return QStringLiteral("/");
}

qint64 freeSpace(const QString &path)
{
    if (path.isEmpty()) return 0;
    // ★ 아직 없는 폴더는 가장 가까운 '있는' 조상 폴더로 잰다(윈도우 전보 2026-10-17 — 같은 코드라 맥도 같았다).
    //   예전엔 QStorageInfo 에 그대로 넘겼다. 없는 폴더면 QStorageInfo 가 무효라 0 이 나오고, pickSavePath 가 그것을
    //   '1번 디스크 공간 부족' 으로 읽어 새로 적은 저장 폴더 대신 보조 경로로 보냈다.
    //   단 디스크 · NAS 연결의 맨 위(volumeTopOf)보다 위로는 가지 않는다 — 빠진 외장 디스크 · 끊긴 NAS 는 예전처럼 0
    //   (위로 올라가면 내장 디스크의 공간을 재서 '넉넉하다' 고 잘못 보고 끊긴 NAS 자리의 내장 디스크에 받았다).
    QString p = QDir::cleanPath(QFileInfo(path).absoluteFilePath());
    bool mountCheck = false;
    const QString top = volumeTopOf(p, &mountCheck);
    while (!QFileInfo::exists(p)) {
        if (p.size() <= top.size()) return 0;            // 디스크 · 연결 자체가 없다
        const int slash = p.lastIndexOf(QLatin1Char('/'));
        if (slash < 0) return 0;
        p = (slash < top.size()) ? top : (slash == 0 ? QStringLiteral("/") : p.left(slash));
    }
    QStorageInfo si(p);
    if (!si.isValid() || !si.isReady()) return 0;
    // ★ 맥만의 함정 — 디스크를 뺀 뒤 /Volumes/<이름> 이 빈 폴더로 남기도 한다(내장 디스크 위). 그 자리에서 재면
    //   내장 디스크의 공간이 나온다. 그 디스크가 정말 붙어 있을 때(뿌리가 그 아래)만 믿는다.
    //   /Volumes/<시스템 디스크> 처럼 / 를 가리키는 바로가기는 예외. 대소문자는 가리지 않는다(APFS 처럼).
    if (mountCheck && !QFileInfo(top).isSymLink()) {
        const QString root = si.rootPath();
        if (!(root.compare(top, Qt::CaseInsensitive) == 0 || root.startsWith(top + QLatin1Char('/'), Qt::CaseInsensitive)))
            return 0;
    }
    return si.bytesAvailable();
}

bool isOffLocalPath(const QString &path)
{
    if (path.isEmpty()) return false;
    const QString p = QDir::cleanPath(QFileInfo(path).absoluteFilePath());
    bool mountCheck = false;
    // ★ NAS 고르기 · 남은 공간 재기와 같은 나눔(volumeTopOf)을 쓴다 — 캡쳐만 다른 기준을 쓰면 Mountain Duck · CloudStorage 의
    //   NAS 폴더가 '내장' 으로 보여 네트워크 위에서 .part 쓰기 + 이름 바꾸기를 했다.
    if (volumeTopOf(p, &mountCheck) != QLatin1String("/")) return true;
    // 그 밖의 네트워크 마운트(사용자가 건 sshfs · rclone · autofs 아래 NFS …) — 경로를 담는 가장 긴 마운트 자리로 판정한다
    QString best;
    bool net = false;
    for (const MountInfo &m : systemMounts()) {
        if (m.on.isEmpty()) continue;
        const bool hit = m.on == QLatin1String("/") || p.compare(m.on, Qt::CaseInsensitive) == 0
                         || p.startsWith(m.on + QLatin1Char('/'), Qt::CaseInsensitive);
        if (hit && m.on.size() > best.size()) { best = m.on; net = isNetworkFs(m); }
    }
    return net;
}

bool saveVolumePresent(const QString &path, QString *topOut)
{
    if (path.isEmpty()) return false;
    const QString p = QDir::cleanPath(QFileInfo(path).absoluteFilePath());
    bool mountCheck = false;
    const QString top = volumeTopOf(p, &mountCheck);
    if (topOut) *topOut = top;
    if (top == QLatin1String("/")) return true;
    if (!QFileInfo::exists(top)) return false;
    // ★ freeSpace 와 같은 함정 — 디스크를 뺀 뒤 /Volumes/<이름> 이 내장 디스크 위의 빈 폴더로 남기도 한다. 거기에 옮기면
    //   내장 디스크에 들어가 '옮겼다' 로 보인다. 그 디스크가 정말 붙어 있을 때(뿌리가 그 아래)만 붙어 있다고 본다.
    if (mountCheck && !QFileInfo(top).isSymLink()) {
        QStorageInfo si(top);
        if (!si.isValid() || !si.isReady()) return false;
        const QString root = si.rootPath();
        return root.compare(top, Qt::CaseInsensitive) == 0 || root.startsWith(top + QLatin1Char('/'), Qt::CaseInsensitive);
    }
    return true;
}

// 한 번 흘려 쓰기 — 1MB 씩 읽어 쓰고, 쓰기 · 닫기 오류와 크기를 본다. 실패하면 쓰던 dst 를 지운다.
static bool streamCopyOnce(const QString &src, const QString &dst, qint64 want, QString *err)
{
    QFile in(src);
    if (!in.open(QIODevice::ReadOnly)) { *err = QStringLiteral("원본 열기 실패: ") + in.errorString(); return false; }
    QFile out(dst);
    if (!out.open(QIODevice::WriteOnly | QIODevice::Truncate)) {
        *err = QStringLiteral("쓰기 열기 실패: ") + out.errorString();
        return false;
    }
    qint64 written = 0;
    for (;;) {
        const QByteArray buf = in.read(1024 * 1024);
        if (buf.isEmpty()) {
            if (in.error() != QFileDevice::NoError) {
                *err = QStringLiteral("원본 읽기 실패: ") + in.errorString();
                out.close(); QFile::remove(dst);
                return false;
            }
            break;
        }
        if (out.write(buf) != buf.size()) {
            *err = QStringLiteral("쓰기 모자람(디스크 공간 · 연결?): ") + out.errorString();
            out.close(); QFile::remove(dst);
            return false;
        }
        written += buf.size();
    }
    in.close();
    const bool flushed = out.flush();
    out.close();
    if (!flushed || out.error() != QFileDevice::NoError) {
        *err = QStringLiteral("닫기 실패: ") + out.errorString();
        QFile::remove(dst);
        return false;
    }
    const qint64 got = QFileInfo(dst).size();
    if (written != want || got != want) {
        *err = QStringLiteral("크기가 맞지 않음(%1 / %2 바이트)").arg(got).arg(want);
        QFile::remove(dst);
        return false;
    }
    return true;
}

#ifndef Q_OS_WIN
// 바깥 복사 도구(cp · ditto) — 백업 쪽과 같이 '끝났다' 를 믿지 않고 크기를 본다(NAS 는 exit 0 인데 비어 있기도 했다).
static bool copyWithTool(const QString &prog, const QStringList &args, const QString &dst, qint64 want,
                         int timeoutMs, QString *err)
{
    QProcess p;
    p.setProcessChannelMode(QProcess::MergedChannels);
    p.start(prog, args);
    const bool finished = p.waitForFinished(timeoutMs);
    if (!finished || p.exitStatus() != QProcess::NormalExit || p.exitCode() != 0) {
        if (p.state() != QProcess::NotRunning) { p.kill(); p.waitForFinished(2000); }
        *err = QStringLiteral("%1 %2(exit=%3): %4").arg(QFileInfo(prog).fileName(),
                    finished ? QStringLiteral("실패") : QStringLiteral("시간 초과")).arg(p.exitCode())
                    .arg(QString::fromUtf8(p.readAll()).trimmed().left(160));
        QFile::remove(dst);   // 반쪽을 남기지 않는다 — 머리(SingleFile 주석)만 있는 반쪽이 '다 받은 캡쳐' 로 읽힌다
        return false;
    }
    const qint64 got = QFileInfo::exists(dst) ? QFileInfo(dst).size() : -1;
    if (got != want) {
        *err = QStringLiteral("%1 뒤 크기가 맞지 않음(%2 / %3 바이트)").arg(QFileInfo(prog).fileName()).arg(got).arg(want);
        QFile::remove(dst);
        return false;
    }
    return true;
}
#endif

bool robustCopyFile(const QString &src, const QString &dst, QString *err)
{
    const QFileInfo sfi(src);
    if (!sfi.isFile()) { if (err) *err = QStringLiteral("원본이 없음: ") + src; return false; }
    const qint64 want = sfi.size();
    const QString dir = QFileInfo(dst).absolutePath();
    const QString part = dst + QStringLiteral(".part");
#ifndef Q_OS_WIN
    // 백업 쪽과 같은 기준 — 1MB/s 를 보장 + 10초(15초 ~ 20분)
    const int toolTimeout = int(qBound(qint64(15000), qint64(10000) + (want / (1024 * 1024)) * 1000, qint64(1200000)));
#endif
    QString e;
    for (int attempt = 1; attempt <= 3; ++attempt) {
        e.clear();
        if (!QDir().mkpath(dir)) {
            e = QStringLiteral("폴더를 만들 수 없음: %1 (%2)").arg(dir,
                    QFileInfo::exists(dir) ? QStringLiteral("있지만 쓸 수 없음") : QStringLiteral("위 폴더가 없거나 쓸 수 없음"));
        } else {
            // [1] <dst>.part 에 다 쓰고 크기를 맞춘 뒤 제 이름으로 — 끊겨도 제 이름에 반쪽이 남지 않는다
            QString e1;
            if (streamCopyOnce(src, part, want, &e1)) {
                if (QFileInfo::exists(dst)) QFile::remove(dst);
                if (QFile::rename(part, dst) && QFileInfo(dst).size() == want) return true;
                e1 = QStringLiteral("이름 바꾸기 실패(.part → 제 이름)");
                QFile::remove(part);
            }
            e = e1;
            // [2] 이름 바꾸기가 안 되는 곳(일부 WebDAV · SMB) — 제 이름에 바로
            QString e2;
            if (streamCopyOnce(src, dst, want, &e2)) return true;
            e += QStringLiteral(" · 바로 쓰기: ") + e2;
#ifndef Q_OS_WIN
            // [3] cp -p → [4] ditto (백업 쪽에서 NAS 에 되던 길)
            if (copyWithTool(QStringLiteral("/bin/cp"), {QStringLiteral("-p"), src, dst}, dst, want, toolTimeout, &e2)) return true;
            e += QStringLiteral(" · ") + e2;
#ifdef Q_OS_MACOS
            if (copyWithTool(QStringLiteral("/usr/bin/ditto"), {src, dst}, dst, want, toolTimeout, &e2)) return true;
            e += QStringLiteral(" · ") + e2;
#endif
#endif
        }
        if (attempt < 3) QThread::msleep(1000);   // NAS 가 깨어나는 시간
    }
    QFile::remove(part);
    if (err) *err = e;
    return false;
}

// 판을 시작할 때 읽은(믿을 만한) 표시 — 일찍 멈춘 판이 다시 적을 때 '끝까지 본 때' 를 물려주고, 끊긴 판은 그대로 되돌린다.
//   끝까지 본 판(표시 없이 시작한 판)은 지금으로 적는다.
//   ★ 걸음(스레드)마다 따로 든다. 한 대상을 옵션만 달리 두 줄로 두면 두 걸음이 함께 도는데, 기록을 같이 쓰면 뒤에 시작한 걸음이
//     앞 걸음의 기록을 지웠다. 그러면 앞 걸음이 '끝까지 본 때' 를 지금으로 적어(일찍 멈췄는데도) 4~5주마다 끝까지 보기가 밀리고,
//     막혀 있던(dropped) 걸음이 표시를 적어 다음 판이 끊어진 조각 위에서 멈출 수 있었다(검토).
//   ★ 파일 조작까지 자물쇠 안에서 한다 — 읽고 지우기 · 적기와 dropCleanWalkMarks 가 엇갈리면 지운 표시가 되살아났다(검토).
//     표시는 판의 처음과 끝에만 만지므로 다른 걸음을 오래 막지 않는다.
struct WalkTaken { QJsonObject mark; bool dropped = false; qint64 atMs = 0; };
static QHash<QString, WalkTaken> s_walkTaken;   // "경로\n스레드" → 그 걸음이 읽은 표시
static QMutex s_walkFullMu;

static QString walkOwnerTail()
{
    return QLatin1Char('\n') + QString::number(reinterpret_cast<quintptr>(QThread::currentThreadId()));
}

// 끊긴 판이 남긴 기록이 쌓이지 않게(1년 켜 두는 앱이다) — 일주일 넘은 것은 버린다. 자물쇠 안에서 부른다.
static void sweepWalkTakenLocked()
{
    if (s_walkTaken.size() < 512) return;
    const qint64 cut = QDateTime::currentMSecsSinceEpoch() - 7LL * 24 * 3600 * 1000;
    for (auto it = s_walkTaken.begin(); it != s_walkTaken.end();)
        it = it->atMs < cut ? s_walkTaken.erase(it) : std::next(it);
}

static QString walkMarkPath(const QString &dir, const QString &kind)
{
    return dir + QStringLiteral("/.hanishiki_walk_") + kind + QStringLiteral(".json");
}

// 끝까지 다시 볼 때까지의 날 수 — 28~35일, 대상 · 목록마다 달리(같은 날 처음 받은 수백 개가 한날에 몰리지 않게)
static int walkFullPeriodDays(const QString &path)
{
    quint32 h = 2166136261u;   // FNV-1a — qHash 는 판마다 씨가 달라 쓸 수 없다
    for (const char ch : path.toUtf8()) { h ^= static_cast<quint8>(ch); h *= 16777619u; }
    return 28 + static_cast<int>(h % 8u);
}

// 읽고 지운다. 믿을 만하면(형식이 같고 끝까지 본 지 오래지 않으면) true — 그 때를 put 에 넘겨 둔다
static bool takeWalkMarkFile(const QString &path)
{
    QMutexLocker lk(&s_walkFullMu);
    const QString key = path + walkOwnerTail();
    QFile f(path);
    if (!f.exists()) {   // 없으면 이 걸음의 지난 기록도 버린다 — 표시 없이 시작한 판은 끝까지 본 판이다(지금으로 적는다)
        s_walkTaken.remove(key);
        return false;
    }
    QJsonObject o;
    if (f.open(QIODevice::ReadOnly)) { o = QJsonDocument::fromJson(f.readAll()).object(); f.close(); }
    QFile::remove(path);
    const QDateTime full = QDateTime::fromString(o.value("full").toString(), Qt::ISODate);
    const QDateTime now = QDateTime::currentDateTime();
    const bool ok = o.value("v").toInt(0) == kWalkMarkFormat && full.isValid() && full <= now.addSecs(3600)
                    && full.daysTo(now) < walkFullPeriodDays(path);
    if (ok) {
        sweepWalkTakenLocked();
        s_walkTaken.insert(key, WalkTaken{o, false, QDateTime::currentMSecsSinceEpoch()});
    } else {
        s_walkTaken.remove(key);
    }
    return ok;
}

bool takeCleanWalkMark(const QString &dir, const QString &kind)
{
    if (dir.isEmpty()) return false;
    return takeWalkMarkFile(walkMarkPath(dir, kind));
}

static void writeWalkMark(const QString &path, const QJsonObject &o)
{
    QSaveFile f(path);
    if (f.open(QIODevice::WriteOnly)) {
        f.write(QJsonDocument(o).toJson(QJsonDocument::Compact));
        f.commit();
    }
}

void putCleanWalkMark(const QString &dir, const QString &kind, const QJsonObject &extra)
{
    if (dir.isEmpty() || !QDir(dir).exists()) return;
    const QString path = walkMarkPath(dir, kind);
    const QDateTime now = QDateTime::currentDateTime();
    QMutexLocker lk(&s_walkFullMu);
    const WalkTaken taken = s_walkTaken.take(path + walkOwnerTail());
    if (taken.dropped) return;   // 걷는 사이 다른 걸음이 '받아 둔 것' 을 바꿨다 — 다음 판이 끝까지 본다
    // 믿을 만한 표시로 시작한 판(일찍 멈췄을 수 있다) — 앞 표시의 때를 물려받는다
    QDateTime full = QDateTime::fromString(taken.mark.value("full").toString(), Qt::ISODate);
    if (!full.isValid()) full = now;      // 표시 없이 시작한 판 = 끝까지 본 판
    QJsonObject o = extra;
    o["at"] = now.toString(Qt::ISODate);
    o["full"] = full.toString(Qt::ISODate);
    o["v"] = kWalkMarkFormat;
    writeWalkMark(path, o);
}

QJsonObject takenWalkMark(const QString &dir, const QString &kind)
{
    QMutexLocker lk(&s_walkFullMu);
    return s_walkTaken.value(walkMarkPath(dir, kind) + walkOwnerTail()).mark;
}

bool restoreWalkMark(const QString &dir, const QString &kind)
{
    if (dir.isEmpty() || !QDir(dir).exists()) return false;
    const QString path = walkMarkPath(dir, kind);
    QMutexLocker lk(&s_walkFullMu);
    const WalkTaken o = s_walkTaken.take(path + walkOwnerTail());
    if (o.mark.isEmpty() || o.dropped) return false;
    writeWalkMark(path, o.mark);   // 읽은 그대로 — 끝까지 본 때도 top 도 물려준다
    return true;
}

QStringList takeCleanWalkMarks(const QString &dir, const QString &prefix)
{
    QStringList kinds;
    if (dir.isEmpty() || prefix.isEmpty()) return kinds;
    static const QString head = QStringLiteral(".hanishiki_walk_");
    {   // 이 걸음의, 이 접두의 지난 기록부터 비운다 — 없는 파일은 아래 고리에 닿지 않아, 멈춘 판이 남긴 옛 때를 다음 판이 물려받았다(검토)
        const QString keyHead = dir + QLatin1Char('/') + head + prefix;
        const QString tail = walkOwnerTail();
        QMutexLocker lk(&s_walkFullMu);
        for (auto it = s_walkTaken.begin(); it != s_walkTaken.end();)
            it = (it.key().startsWith(keyHead) && it.key().endsWith(tail)) ? s_walkTaken.erase(it) : std::next(it);
    }
    const QStringList names = QDir(dir).entryList({head + prefix + QStringLiteral("*.json")}, QDir::Files | QDir::Hidden);
    for (const QString &n : names) {
        if (takeWalkMarkFile(dir + QLatin1Char('/') + n))   // 오래된 · 형식이 다른 표시는 지우기만 한다
            kinds << n.mid(head.size(), n.size() - head.size() - 5);   // ".json" 앞까지
    }
    return kinds;
}

void dropCleanWalkMarks(const QString &dir, const QString &prefix)
{
    if (dir.isEmpty() || prefix.isEmpty()) return;
    static const QString head = QStringLiteral(".hanishiki_walk_");
    const QString keyHead = dir + QLatin1Char('/') + head + prefix;
    QMutexLocker lk(&s_walkFullMu);
    for (auto it = s_walkTaken.begin(); it != s_walkTaken.end(); ++it)
        if (it.key().startsWith(keyHead)) it->dropped = true;   // 도는 걸음 모두(누구의 것이든)
    for (const QString &n : QDir(dir).entryList({head + prefix + QStringLiteral("*.json")}, QDir::Files | QDir::Hidden))
        QFile::remove(dir + QLatin1Char('/') + n);
}

QSet<QString> takeWalkFailures(const QString &dir, const QString &kind)
{
    QSet<QString> ids;
    if (dir.isEmpty()) return ids;
    const QString path = dir + QStringLiteral("/.hanishiki_walkfail_") + kind + QStringLiteral(".json");
    QFile f(path);
    if (!f.exists()) return ids;
    if (f.open(QIODevice::ReadOnly)) {
        for (const QJsonValue &v : QJsonDocument::fromJson(f.readAll()).object().value("ids").toArray())
            if (!v.toString().isEmpty()) ids.insert(v.toString());
        f.close();
    }
    QFile::remove(path);
    return ids;
}

void putWalkFailures(const QString &dir, const QString &kind, const QSet<QString> &ids)
{
    const QString path = dir + QStringLiteral("/.hanishiki_walkfail_") + kind + QStringLiteral(".json");
    if (ids.isEmpty()) { QFile::remove(path); return; }
    if (dir.isEmpty() || !QDir(dir).exists()) return;
    QJsonArray a;
    QStringList sorted(ids.begin(), ids.end());
    sorted.sort();
    for (const QString &s : sorted) a.append(s);
    QSaveFile f(path);
    if (f.open(QIODevice::WriteOnly)) {
        f.write(QJsonDocument(QJsonObject{{"at", QDateTime::currentDateTime().toString(Qt::ISODate)}, {"ids", a}}).toJson(QJsonDocument::Compact));
        f.commit();
    }
}

QString pickSavePath(const QString &primary, const QString &secondary, double thresholdGB)
{
    auto expand = [](const QString &p) {
        QString r = p;
        if (r.startsWith(QLatin1Char('~'))) r.replace(0, 1, QDir::homePath());
        return r;
    };
    QString p1 = expand(primary);
    QString p2 = expand(secondary);
    const qint64 thresholdBytes = static_cast<qint64>(thresholdGB * 1024.0 * 1024.0 * 1024.0);

    // p1이 비어있으면 p2 (있으면), 아니면 빈 문자열
    if (p1.isEmpty()) return p2;
    // p1이 충분하거나 p2가 비어있으면 p1
    if (freeSpace(p1) >= thresholdBytes || p2.isEmpty()) return p1;
    // p2가 충분하면 p2, 아니면 p1 (사용자에게 fallback 노출)
    if (freeSpace(p2) >= thresholdBytes) return p2;
    return p1;
}

QString jsStringLiteral(const QString &s)
{
    QJsonArray a; a.append(s);
    QString j = QString::fromUtf8(QJsonDocument(a).toJson(QJsonDocument::Compact));
    if (j.length() >= 2 && j.startsWith('[') && j.endsWith(']'))
        return j.mid(1, j.length() - 2);
    return "\"\"";
}

QString checkFileIntegrity(const QString &filePath)
{
    QFileInfo fi(filePath);
    if (!fi.exists()) return "파일 없음";
    qint64 size = fi.size();
    if (size == 0) return "0 byte (다운 실패)";

    QString ext = fi.suffix().toLower();
    static const QSet<QString> imgExts = {"jpg","jpeg","png","gif","webp","avif","bmp","tiff","heic"};
    static const QSet<QString> vidExts = {"mp4","mov","webm","mkv","avi","m4v"};

    // 이미지 — QImage 로 load 시도 (빠른 검증)
    if (imgExts.contains(ext)) {
        if (size < 100) return QString("너무 작음 (%1 byte)").arg(size);

        // ★ 디코더가 없는 형식을 '손상' 이라고 부르면 안 된다(윈도우와 같다).
        //   맥 번들의 Qt 는 heic(qmacheif)·webp·tiff 는 읽지만 avif 디코더가 없다. 그래서 멀쩡한
        //   avif 가 모두 "이미지 디코딩 실패 (손상)" 으로 찍혔다 — 아카이빙 앱에서 사용자가 멀쩡한
        //   자료를 지우게 만드는 말이다. 읽을 수 없는 형식이면 매직 바이트만 보고 정직하게 보고한다.
        static const QSet<QByteArray> readable = []{
            QSet<QByteArray> s;
            for (const QByteArray &f : QImageReader::supportedImageFormats()) s.insert(f);
            return s;
        }();
        const QByteArray extBa = ext.toLatin1();
        const bool canDecode = readable.contains(extBa)
                            || (ext == "jpg"  && readable.contains("jpeg"))
                            || (ext == "tiff" && readable.contains("tif"));
        if (!canDecode) {
            QFile f(filePath);
            if (!f.open(QIODevice::ReadOnly)) return "파일 열기 실패";
            const QByteArray head = f.read(16);
            f.close();
            if (head.size() < 12) return "헤더 읽기 실패";
            bool magicOk = false;
            if (ext == "webp")
                magicOk = head.startsWith("RIFF") && head.mid(8, 4) == "WEBP";
            else if (ext == "avif" || ext == "heic")
                magicOk = head.mid(4, 4) == "ftyp";
            else if (ext == "tiff" || ext == "tif")
                magicOk = head.startsWith("II*") || head.startsWith("MM");
            else
                magicOk = true;   // 판단 근거가 없으면 손상이라 부르지 않는다
            if (!magicOk) {
                // 이름만 .avif 이고 내용은 JPEG · PNG 인 파일(서버가 Accept 에 따라 다른 형식을 준다)은 멀쩡하다 — 내용으로 읽어 본다
                QImage byContent;
                if (byContent.load(filePath) && !byContent.isNull()) return QString();
                return QString("%1 헤더가 아님 (손상)").arg(ext.toUpper());
            }
            return QString();     // 더 볼 수단이 없다 — 정상으로 둔다
        }

        QImage img;
        if (!img.load(filePath)) return "이미지 디코딩 실패 (손상)";
        if (img.width() < 1 || img.height() < 1) return "이미지 크기 0";
        return QString();  // OK
    }

    // 비디오 — 최소 크기 + magic byte
    if (vidExts.contains(ext)) {
        if (size < 1024) return QString("비디오 너무 작음 (%1 byte)").arg(size);
        QFile f(filePath);
        if (!f.open(QIODevice::ReadOnly)) return "파일 열기 실패";
        QByteArray head = f.read(12);
        f.close();
        if (head.size() < 12) return "헤더 읽기 실패";
        // MP4: ftyp box (offset 4)
        if (ext == "mp4" || ext == "m4v" || ext == "mov") {
            if (head.mid(4, 4) != "ftyp") return "MP4 헤더 손상 (ftyp 없음)";
        }
        // WebM/MKV: EBML magic 0x1A 45 DF A3
        if (ext == "webm" || ext == "mkv") {
            if (static_cast<unsigned char>(head[0]) != 0x1A
                || static_cast<unsigned char>(head[1]) != 0x45
                || static_cast<unsigned char>(head[2]) != 0xDF
                || static_cast<unsigned char>(head[3]) != 0xA3) {
                return "WebM/MKV 헤더 손상";
            }
        }
        return QString();
    }

    // HTML — <html 또는 <!DOCTYPE 존재 확인
    if (ext == "html" || ext == "htm") {
        if (size < 100) return QString("HTML 너무 작음 (%1 byte)").arg(size);
        QFile f(filePath);
        if (!f.open(QIODevice::ReadOnly)) return "파일 열기 실패";
        QByteArray head = f.read(8192).toLower();
        f.close();
        if (!head.contains("<html") && !head.contains("<!doctype")) {
            return "HTML 태그 없음 (손상 또는 잘못된 파일)";
        }
        return QString();
    }

    // 기타 — 100 byte 이상이면 OK
    if (size < 100) return QString("너무 작음 (%1 byte)").arg(size);
    return QString();
}

QString resolveTempBase(const QString &userConfigTempDir)
{
    // ★ 사용자 임시 디스크 시스템 — 시스템 /tmp 절대 사용 X.
    //   1순위: 사용자가 설정한 tempDir (외장 SSD / NAS 등)
    //   2순위: AppDataLocation (~/Library/Application Support/Miyo/Chernobyl/temp)
    //          시스템 /tmp 가 아니라 앱 전용 영구 폴더 — 권한 + 자동 정리 안 됨
    //   ★ /tmp 같은 시스템 temp 는 macOS 가 주기적으로 청소 → 작업 중 파일 사라질 수 있음
    if (!userConfigTempDir.isEmpty() && QDir(userConfigTempDir).exists()) {
        return userConfigTempDir;
    }
    if (!userConfigTempDir.isEmpty()) {
        if (QDir().mkpath(userConfigTempDir)) return userConfigTempDir;
    }
    // Fallback — app data 안 temp (시스템 /tmp 안 씀, 청소 안 됨)
    QString fallback = QStandardPaths::writableLocation(QStandardPaths::AppDataLocation) + "/temp";
    QDir().mkpath(fallback);
    return fallback;
}


QList<MountInfo> systemMounts()
{
    QList<MountInfo> out;
#ifdef Q_OS_MACOS
    struct statfs *mnt = nullptr;
    const int n = getmntinfo(&mnt, MNT_NOWAIT);
    for (int i = 0; i < n && mnt; ++i) {
        MountInfo m;
        // ★ Qt 가 다른 모든 경로를 읽는 방식(QFile::decodeName — 맥에선 NFC)으로 읽는다. NetAuth 등이 NFD 로 만든 마운트 자리
        //   (한글 · 가나 이름의 NAS)가 QDir::entryList · canonicalFilePath(NFC)와 어긋나 로컬로 보이던 것(검토, r54)
        m.from = QFile::decodeName(mnt[i].f_mntfromname);
        m.on = QFile::decodeName(mnt[i].f_mntonname);
        m.fstype = QString::fromUtf8(mnt[i].f_fstypename).toLower();
        m.local = (mnt[i].f_flags & MNT_LOCAL) != 0;
        m.readOnly = (mnt[i].f_flags & MNT_RDONLY) != 0;
        out << m;
    }
#endif
    return out;
}

bool isNetworkFs(const MountInfo &m)
{
    // ★ 블록 장치에서 온 것은 로컬이다 — macFUSE 위의 NTFS-3G · ext4 외장 디스크(종류 이름에 fuse 가 든다)를 NAS 로 여겨
    //   외장 모드에서 빠지고 NAS 감시가 붙던 것(검토, r54). 네트워크 FUSE(sshfs · rclone · 옛 Mountain Duck)는 원천이 /dev/ 가
    //   아니고, '-o local' 로 걸지 않는 한 MNT_LOCAL 도 없다.
    if (m.from.startsWith(QLatin1String("/dev/"))) return false;
    static const QStringList kNet = {"smbfs", "nfs", "nfs4", "webdav", "afpfs", "ftp", "cifs"};
    if (kNet.contains(m.fstype)) return true;
    if (m.fstype.contains(QLatin1String("fuse"))) return !m.local;
    if (m.fstype == QLatin1String("autofs") || m.fstype == QLatin1String("devfs")) return false;
    return !m.local;
}

QSet<QString> networkVolumeNames()
{
    QSet<QString> names;
    for (const MountInfo &m : systemMounts())
        if (isNetworkFs(m) && m.on.startsWith(QLatin1String("/Volumes/")))
            names.insert(m.on.mid(9));
    return names;
}

} // namespace Common
