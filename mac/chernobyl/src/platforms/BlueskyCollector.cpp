#include "BlueskyCollector.h"
#include "core/HanishikiBackend.h"
#include "core/Common.h"

#include <QThread>
#include <QDir>
#include <QFile>
#include <QJsonDocument>
#include <QJsonArray>
#include <QProcess>
#include <QProcessEnvironment>
#include <QDirIterator>
#include <QDateTime>
#include <QFileInfo>
#include <QMap>
#include <QCoreApplication>
#include <QStandardPaths>
#include <QElapsedTimer>
#include <QNetworkCookie>
#include "xlsxdocument.h"

BlueskyCollector::BlueskyCollector(HanishikiBackend *backend, QObject *parent)
    : QObject(parent)
    , m_backend(backend)
{
}

BlueskyCollector::~BlueskyCollector()
{
    stopDaemon();
}

// ── Python Daemon Management ──

bool BlueskyCollector::startDaemonMulti(const QJsonArray &accounts)
{
    QJsonObject firstAccount = accounts[0].toObject();
    QJsonObject initArgs;
    initArgs["handle"] = firstAccount["handle"].toString();
    initArgs["password"] = firstAccount["password"].toString();

    // Pass all accounts for rotation
    QJsonArray acctArray;
    for (const auto &a : accounts) {
        QJsonObject acct = a.toObject();
        QJsonObject entry;
        entry["handle"] = acct["handle"].toString();
        entry["password"] = acct["password"].toString();
        acctArray.append(entry);
    }
    initArgs["accounts"] = acctArray;

    return startDaemon(firstAccount["handle"].toString(), firstAccount["password"].toString(), initArgs);
}

bool BlueskyCollector::startDaemon(const QString &handle, const QString &password, QJsonObject customInitArgs)
{
    stopDaemon();

    QString scriptPath = Common::activeToolScriptPath(QStringLiteral("bluesky_daemon.py"));
    if (!QFile::exists(scriptPath))
        scriptPath = QCoreApplication::applicationDirPath() + "/../../resources/tools/bluesky_daemon.py";
    if (!QFile::exists(scriptPath)) {
        m_backend->log("bluesky_daemon.py not found", "error", "bluesky");
        return false;
    }

    QJsonObject initArgs;
    if (!customInitArgs.isEmpty()) {
        initArgs = customInitArgs;
    } else {
        initArgs["handle"] = handle;
        initArgs["password"] = password;
    }
    // ★ 자격증명을 명령줄로 넘기지 않는다.
    //   macOS 에서 프로세스 명령줄은 ps 로 같은 기계의 아무 프로세스나 읽을 수 있다.
    //   예전에는 여기 JSON 에 앱 비밀번호 이 그대로 들어가 ps 출력에 찍혔다(실제로 확인했다).
    //   데몬은 어차피 stdin 으로 명령을 주고받으므로, 첫 줄로 넘긴다.
    QString argsJson = QString::fromUtf8(QJsonDocument(initArgs).toJson(QJsonDocument::Compact));

    // ★ 부모를 주면 안 된다. this(BlueskyCollector)는 메인 스레드에서 만들어졌고,
    //   이 함수는 수집 워커 스레드에서 돈다. 부모가 있으면 QProcess 가 부모의
    //   스레드(메인)에 속하게 되는데, start() 는 여기(워커)에서 부른다.
    //   그러면 Qt 가 이렇게 경고하고, 이어서 앱이 죽는다:
    //     QWinEventNotifier: Event notifiers cannot be enabled or disabled from another thread
    //     QObject::moveToThread: Current thread is not the object's thread
    //     → Qt6Core 접근 위반(0xc0000005)
    //   TwitterCollector 는 같은 이유로 이미 부모 없이 만들고 있었다. 여기만 안 고쳐져 있었다.
    //   부모가 없어도 새지 않는다 — stopDaemon() 이 명시적으로 지우고, 소멸자가 그것을 부른다.
    {
        QMutexLocker lock(&m_daemonMutex);   // 없애는 쪽과 같은 자물쇠
        m_daemon = new QProcess();
    }
    m_daemon->setProcessEnvironment(Common::bundledProcessEnv());

    // 번들 Python 우선 → system fallback
    QStringList pythons = Common::pythonCandidates();
    bool started = false;
    for (const auto &python : pythons) {
        m_daemon->start(python, {scriptPath, QStringLiteral("--stdin-args")});
        if (m_daemon->waitForStarted(5000)) {
            // 첫 줄 = 초기화 인자. 이후 줄은 평소대로 명령 통로.
            m_daemon->write(argsJson.toUtf8() + "\n");
            m_daemon->waitForBytesWritten(3000);
            m_daemonPid = m_daemon->processId();   // 이 스레드에서만 읽는다
            started = true;
            m_backend->log("Daemon: " + python, "info", "bluesky");
            break;
        }
    }
    if (!started) {
        m_backend->log("Python not found", "error", "bluesky");
        delete m_daemon;
        m_daemon = nullptr;
        return false;
    }

    // ★ 실패했을 때 왜 실패했는지 남긴다.
    //   예전에는 어떤 이유로 실패하든 "Daemon: never became ready" 한 줄이 전부였다.
    //   로그인 실패인지, 요금 제한인지, 파이썬이 traceback 을 뱉고 죽은 것인지 구분할 수가
    //   없어서 사용자도 우리도 원인을 못 찾았다. 데몬은 오류를 JSON 으로 잘 내보내는데
    //   (실측: 잘못된 계정으로 띄우면 0.2초 만에 error 줄이 나온다) 그것이 stdout 이 아닌
    //   경로로 죽거나 형식이 어긋나면 통째로 사라졌다.
    //   stderr 와 종료 코드, 그리고 해석하지 못한 줄까지 함께 보고한다.
    auto reportDaemonFailure = [this](const QString &why) {
        m_backend->log("Bluesky 데몬 실패: " + why, "error", "bluesky");
        if (m_daemon) {
            const QString err = QString::fromUtf8(m_daemon->readAllStandardError()).trimmed();
            if (!err.isEmpty()) {
                const QStringList lines = err.split('\n');
                const int from = qMax(0, lines.size() - 8);   // 마지막 8줄이면 원인은 보인다
                for (int i = from; i < lines.size(); ++i)
                    m_backend->log("  │ " + lines[i].trimmed(), "error", "bluesky");
            }
            if (m_daemon->state() == QProcess::NotRunning)
                m_backend->log(QString("  └ 데몬이 종료됨 (코드 %1)").arg(m_daemon->exitCode()),
                               "error", "bluesky");
        }
    };

    // Wait for "ready" signal
    if (!m_daemon->waitForReadyRead(30000)) {
        reportDaemonFailure("30초 안에 아무 응답이 없었습니다");
        stopDaemon();
        return false;
    }

    while (m_daemon->canReadLine() || m_daemon->waitForReadyRead(3000)) {
        QByteArray line = m_daemon->readLine().trimmed();
        if (line.isEmpty()) continue;
        QJsonParseError perr;
        QJsonObject msg = QJsonDocument::fromJson(line, &perr).object();
        if (perr.error != QJsonParseError::NoError) {
            // JSON 이 아니면 그냥 버리지 말고 보여 준다 — 파이썬 경고·traceback 이 여기로 온다.
            m_backend->log("  │ " + QString::fromUtf8(line.left(300)), "warning", "bluesky");
            continue;
        }

        if (msg.contains("error")) {
            m_backend->log("Daemon error: " + msg["error"].toString(), "error", "bluesky");
            reportDaemonFailure("로그인 또는 초기화 실패");
            stopDaemon();
            return false;
        }
        if (msg.contains("log")) {
            m_backend->log("Daemon: " + msg["log"].toString(), "info", "bluesky");
        }
        if (msg["status"].toString() == "ready") {
            m_daemonReady = true;
            m_backend->log("Daemon ready", "success", "bluesky");
            return true;
        }
    }

    reportDaemonFailure("ready 신호 없이 출력이 끊겼습니다");
    stopDaemon();
    return false;
}

void BlueskyCollector::stopDaemon()
{
    m_daemonReady = false;

    // ★ 이 함수에는 두 스레드가 동시에 들어온다.
    //   실측 로그(2026-09-11 23:19:14.158 과 .187)에서 같은 pid 로 0.03초 안에 두 번
    //   진입했다 — 하나는 수집 워커가 끝나면서, 하나는 메인 스레드가 collector 를
    //   지우면서 불렀다. 둘 다 같은 포인터를 들고 정리로 달려가면 이중 해제가 된다.
    //   실측: Qt6Core.dll 접근 위반 0xc0000005.
    //   그래서 잠그고 포인터를 '가져가면서' 비운다 — 두 번째로 들어온 쪽은 빈손이 된다.
    QProcess *daemon = nullptr;
    qint64 pid = 0;
    {
        QMutexLocker lock(&m_daemonMutex);
        daemon = m_daemon;
        pid = m_daemonPid;
        m_daemon = nullptr;
        m_daemonPid = 0;
    }
    if (!daemon) return;

    // ★ QProcess 는 '만든 스레드' 에서만 만져야 한다.
    //   이 데몬은 수집 워커 스레드에서 new/start 된다. 그런데 stopDaemon() 은 다른
    //   스레드에서도 불린다 — 다음 수집의 워커, 소멸자, 메인 스레드의 중지 버튼.
    //   그대로 write/waitForFinished/kill/delete 를 하면 Qt 가 이렇게 경고하고 죽는다:
    //     QWinEventNotifier: Event notifiers cannot be enabled or disabled from another thread
    //   실측: 内閣会 폴링 도중 중지 → 수집 시작 이면 매번 재현됐다(0xc000000d).
    //   HttpClient 의 QNetworkAccessManager 와 같은 종류의 문제다.
    QThread *const owner = daemon->thread();
    QThread *const here = QThread::currentThread();
    qDebug() << "[Bluesky] stopDaemon 진입 — 만든 스레드:" << (owner ? owner->objectName() : QString("(사라짐)"))
             << "지금 스레드:" << here->objectName() << "pid:" << pid
             << "만든 스레드가 도는 중:" << (owner ? owner->isRunning() : false);

    if (owner && owner != here) {
        // 만든 스레드가 아직 살아 있다 — 객체는 건드리지 않는다.
        //   프로세스는 pid 로 끊고(그래야 상대가 붙들고 있던 대기가 풀린다),
        //   객체 정리는 제 스레드에 맡긴다.
        Common::killProcessByPid(pid);
        qDebug() << "[Bluesky] stopDaemon: pid 로 끊음 — 이제 제 스레드에 정리를 맡긴다";
        QMetaObject::invokeMethod(daemon, &QObject::deleteLater);
        qDebug() << "[Bluesky] stopDaemon: deleteLater 예약 완료";
        return;
    }

    // 만든 스레드가 이미 사라졌다면 thread() 가 0 이다. 그때는 지금 스레드로 데려올 수
    // 있다 — Qt 가 명시적으로 허용하는 유일한 경우(스레드 없는 객체 → 현재 스레드).
    if (!owner) {
        qDebug() << "[Bluesky] stopDaemon: 만든 스레드가 사라져 지금 스레드로 데려온다";
        daemon->moveToThread(here);
    }

    if (daemon->state() == QProcess::Running) {
        daemon->write("{\"action\":\"quit\"}\n");
        daemon->waitForFinished(3000);
        if (daemon->state() == QProcess::Running) {
#ifndef Q_OS_WIN
            // 자식부터 — quit 을 못 들은 데몬은 ffmpeg 를 돌리는 중이다. 데몬만 죽이면 고아가 되어 영상을 끝까지 받는다(검토)
            if (pid > 0) QProcess::execute("/usr/bin/pkill", {"-TERM", "-P", QString::number(pid)});
#endif
            daemon->kill();
            daemon->waitForFinished(2000);
        }
    }
    delete daemon;
    qDebug() << "[Bluesky] stopDaemon: 같은 스레드에서 정리 완료";
}

void BlueskyCollector::processOutputLines(const QByteArray &data)
{
    // Process intermediate log/progress lines from daemon
    for (const auto &line : data.split('\n')) {
        if (line.trimmed().isEmpty()) continue;
        QJsonObject msg = QJsonDocument::fromJson(line.trimmed()).object();
        if (msg.contains("log")) {
            m_backend->log(msg["log"].toString(), "info", "bluesky");
        }
        if (msg.contains("progress")) {
            QJsonObject p = msg["progress"].toObject();
            m_backend->updateStats(p["count"].toInt(), p["media"].toInt(),
                                   p["status"].toString("수집 중..."), "bluesky");
        }
    }
}

QJsonObject BlueskyCollector::sendCommand(const QJsonObject &cmd, const std::atomic<bool> &isRunning, int timeoutMs)
{
    if (!m_daemon || !m_daemonReady) return {{"error", "Daemon not available"}};

    int lastCount = 0, lastMedia = 0;  // 마지막 progress 값 (중지 시 반환용)
    // 마지막 progress 의 새 글 수 · 가장 새 제 글(중지 · 시간 초과 때도 대상 목록에 남기려고). 기본 QJsonValue 는 Null 이라
    //   '받은 적 없음' 을 가리려면 Undefined 로 시작해야 한다(Null 이면 '새 0' 으로 적혔다 — 검토)
    QJsonValue lastFresh(QJsonValue::Undefined), lastNewest(QJsonValue::Undefined);

    QByteArray cmdLine = QJsonDocument(cmd).toJson(QJsonDocument::Compact) + "\n";
    m_daemon->write(cmdLine);

    QByteArray buffer;
    QElapsedTimer timer;
    timer.start();

    // Bluesky collections can take very long (hours for large accounts)
    // Read output lines as they come, looking for a final result
    while (isRunning && timer.elapsed() < timeoutMs) {
        int remaining = timeoutMs - static_cast<int>(timer.elapsed());
        if (remaining <= 0) break;

        if (!m_daemon->waitForReadyRead(qMin(remaining, 500))) {
            if (m_daemon->state() != QProcess::Running) {
                m_backend->log("Daemon died", "error", "bluesky");
                stopDaemon();
                return {{"error", "Daemon died"}};
            }
            continue;
        }

        buffer += m_daemon->readAll();

        // Process all complete lines
        while (buffer.contains('\n')) {
            int nlIdx = buffer.indexOf('\n');
            QByteArray line = buffer.left(nlIdx).trimmed();
            buffer = buffer.mid(nlIdx + 1);

            if (line.isEmpty()) continue;

            QJsonObject msg = QJsonDocument::fromJson(line).object();

            // Log messages
            if (msg.contains("log")) {
                QString logMsg = msg["log"].toString();
                // Rate Limit 로그는 Python 데몬이 자체 처리 (대기/중지 모드)
                // C++ 에서는 로그만 전달
                if (logMsg.contains("Rate Limit") || logMsg.contains("rate limit"))
                    m_backend->log(logMsg, "warning", "bluesky");
                else
                    m_backend->log(logMsg, "info", "bluesky");
                continue;
            }
            // Progress updates
            if (msg.contains("progress")) {
                QJsonObject p = msg["progress"].toObject();
                lastCount = p["count"].toInt();
                lastMedia = p["media"].toInt();
                if (p.contains("fresh")) lastFresh = p["fresh"];
                if (p.contains("newest")) lastNewest = p["newest"];
                m_backend->updateStats(lastCount, lastMedia,
                                       p["status"].toString("수집 중..."), "bluesky");
                continue;
            }
            // Final result (has "status" or "error" key but NOT "log" or "progress")
            if (msg.contains("status") || msg.contains("error")) {
                return msg;
            }
        }
    }

    // 중지/타임아웃 시에도 마지막 progress 값 반환
    if (!isRunning) {
        QJsonObject r;
        r["error"] = "Stopped by user";
        r["count"] = lastCount;
        r["media"] = lastMedia;
        if (!lastFresh.isUndefined()) r["new_count"] = lastFresh;
        if (!lastNewest.isUndefined()) r["newest"] = lastNewest;
        return r;
    }
    QJsonObject t{{"error", "Timeout"}};
    if (!lastFresh.isUndefined()) t["new_count"] = lastFresh;
    if (!lastNewest.isUndefined()) t["newest"] = lastNewest;
    return t;
}

// ── Main collect ──

void BlueskyCollector::collect(const QJsonObject &config, const std::atomic<bool> &isRunning)
{
    // Read first account from accounts array
    QJsonArray accounts = config["accounts"].toArray();
    if (accounts.isEmpty()) {
        m_backend->log("계정을 먼저 추가하세요", "error", "bluesky");
        return;
    }

    QJsonObject firstAccount = accounts[0].toObject();
    QString handle = firstAccount["handle"].toString();
    QString password = firstAccount["password"].toString();

    if (handle.isEmpty() || password.isEmpty()) {
        m_backend->log("핸들과 앱 비밀번호를 입력하세요", "error", "bluesky");
        return;
    }

    // Start Python daemon with all accounts
    m_backend->log(handle + " 로그인 중... (계정 " + QString::number(accounts.size()) + "개)", "info", "bluesky");
    if (!startDaemonMulti(accounts)) {
        m_backend->log("Bluesky daemon start failed", "error", "bluesky");
        return;
    }

    QString target = config["target"].toString();
    if (target.isEmpty()) target = handle;
    target = target.trimmed();
    if (target.startsWith("@")) target = target.mid(1);

    QString type = config["type"].toString("posts");
    // ★ 화면의 '미디어만' 은 media_only 로 오는데 데몬은 media 만 안다 — 'Unknown action' 으로 아무것도 안 받았다
    if (type == QLatin1String("media_only")) type = QStringLiteral("media");
    // ★ 대상 목록의 다중 수집은 replies · reposts 로 보낸다(단일은 includeReplies · includeReposts) — 둘 다 읽는다.
    //   예전엔 다중 수집에서 대상별 '답글포함' · '리포스트' 가 먹지 않았다.
    const bool incReplies = config.contains("includeReplies") ? config["includeReplies"].toBool(true) : config["replies"].toBool(true);
    const bool incReposts = config.contains("includeReposts") ? config["includeReposts"].toBool(true) : config["reposts"].toBool(true);
    // 이미 받은 글이 이만큼 이어지면 그 종류를 끝냄(0 = 끝까지) — 데몬이 엑셀로 '이미 받은 글' 을 안다
    const int stopAfterKnown = qMax(0, config["stopAfterKnown"].toInt(0));
    // 데몬이 돌려준 이번 판 결과를 대상 목록에 남긴다(새 글 수 · 가장 새 제 글 · 일찍 멈춤 · API 오류)
    auto noteResult = [this](const QJsonObject &result, const QString &what) {
        if (result.contains("new_count")) m_backend->noteTrackFresh(result["new_count"].toInt(0));
        const qint64 newest = static_cast<qint64>(result["newest"].toDouble(0));
        if (newest > 0) m_backend->noteTrackNewest(newest);
        if (result["stopped_known"].toInt(0) > 0) m_backend->noteTrackEarlyStop(result["stopped_known"].toInt(0));
        if (result.contains("api_error"))
            m_backend->log(QString("%1: 블루스카이가 도중에 오류로 답해 거기까지만 받았습니다 — %2").arg(what, result["api_error"].toString().left(200)),
                           "error", "bluesky");
    };

    // Rate Limit 옵션
    m_rateLimitWait = config["rateLimitWait"].toBool(false);
    m_rateLimitWaitMins = config["rateLimitWaitMins"].toInt(5);
    if (m_rateLimitWaitMins < 1) m_rateLimitWaitMins = 1;
    if (m_rateLimitWaitMins > 60) m_rateLimitWaitMins = 60;

    // Build save path
    QString basePath = config["path"].toString();
    if (basePath.isEmpty()) basePath = QDir::homePath() + "/Downloads";
    basePath.replace("~", QDir::homePath());

    // ── ALL: 전체 수집 모드 ──
    if (type == "all") {
        m_backend->log("═══ 전체 수집 모드 (Rate Limit 자동 대기) ═══", "success", "bluesky");
        QStringList subTypes = {"posts", "replies", "likes", "comments", "followers", "following", "profile"};
        int step = 0;
        int totalCount = 0, totalMedia = 0;

        for (const auto &subType : subTypes) {
            step++;
            if (!isRunning) break;

            m_backend->log(QString("▶ [%1/%2] %3 수집...").arg(step).arg(subTypes.size()).arg(subType), "info", "bluesky");

            QJsonObject cmd;
            cmd["action"] = subType;
            cmd["target"] = target;
            cmd["save_path"] = basePath;
            cmd["download_media"] = config["media"].toBool(true);
            cmd["exif"] = config["exif"].toBool(true);
            cmd["include_replies"] = incReplies;
            cmd["include_reposts"] = incReposts;
            cmd["stop_after_known"] = stopAfterKnown;
            // 전체 다운로드 모드: 항상 대기+재시도 (15분)
            cmd["rl_mode"] = "wait";
            cmd["rl_wait_mins"] = 15;
            // 최대 수집 수(0 = 전체) — 종류마다 이 개수까지. 예전엔 넘기지 않아
            // 5 를 넣어도 7종을 끝까지 받았다(실측 2026-09-15: 10분에 465파일).
            cmd["max_count"] = qMax(0, config["count"].toInt(0));
            // ★ 화면의 '기간 지정' — 예전엔 데몬에 넘기지 않아 기간을 골라도 전부 받았다(검토). 데몬이 일본 시간의 하루로 거른다
            if (config["mode"].toString() == QLatin1String("period")) {
                cmd["mode"] = "period";
                cmd["since"] = config["since"].toString();
                cmd["until"] = config["until"].toString();
            }

            QJsonObject result = sendCommand(cmd, isRunning, 24 * 3600 * 1000);

            // count/media는 error 시에도 있을 수 있음 (중지 시 마지막 progress)
            int count = result["count"].toInt(result["posts"].toInt(0));
            int media = result["media"].toInt(0);
            totalCount += count;
            totalMedia += media;
            noteResult(result, subType);

            if (result.contains("gone")) {
                // ★ 없는 계정(r58) — 오류가 아니라 '없음'. 대상 목록이 표시하고 다음 판부터 한동안 건너뛴다.
                const QString g = result["gone"].toString();
                m_backend->noteTrackGone(g);
                m_backend->log(QString("@%1 — %2 · 이 계정은 다음 판부터 한동안 건너뜁니다(대상 목록에 표시)")
                                   .arg(target, g == "deleted" ? QStringLiteral("없는 계정") : QStringLiteral("볼 수 없는 계정(") + g + ")"),
                               "warning", "bluesky");
                break;
            }
            if (result.contains("error")) {
                QString err = result["error"].toString();
                if (count > 0)
                    m_backend->log(QString("%1 중단: %2건").arg(subType).arg(count), "warning", "bluesky");
                else
                    m_backend->log(subType + " 오류: " + err, "warning", "bluesky");
                if (err.contains("Profile not found") || err.contains("not found") || err.contains("InvalidRequest")) {
                    m_backend->log("❌ 사용자를 찾을 수 없습니다. 핸들을 확인해주세요.", "error", "bluesky");
                    break;
                }
            } else {
                m_backend->log(QString("%1 완료: %2건").arg(subType).arg(count), "success", "bluesky");
                m_backend->noteTrackReached();   // 대상에 닿았다(r58)
            }
        }

        m_backend->log(QString("═══ 전체 수집 완료! 합계: %1건, 미디어: %2 ═══").arg(totalCount).arg(totalMedia), "success", "bluesky");
        m_backend->updateStats(totalCount, totalMedia, "완료", "bluesky");
        stopDaemon();
        return;
    }

    // Build command for daemon
    QJsonObject cmd;
    cmd["action"] = type;
    cmd["target"] = target;
    cmd["save_path"] = basePath;
    cmd["download_media"] = config["media"].toBool(true);
    cmd["exif"] = config["exif"].toBool(true);
    // ★ 화면의 '답글 포함'·'리포스트 포함' — 예전엔 보내기만 하고 아무도 안 읽어서
    //   체크를 풀어도 그대로 다 받았다. 데몬까지 내려 준다.
    cmd["include_replies"] = incReplies;
    cmd["include_reposts"] = incReposts;
    cmd["stop_after_known"] = stopAfterKnown;
    // Rate Limit 모드: 사용자 선택에 따라
    cmd["rl_mode"] = m_rateLimitWait ? "wait" : "stop";
    cmd["rl_wait_mins"] = m_rateLimitWaitMins;
    cmd["max_count"] = qMax(0, config["count"].toInt(0));   // 최대 수집 수(0 = 전체)
    if (config["mode"].toString() == QLatin1String("period")) {   // 화면의 '기간 지정' — 데몬이 일본 시간의 하루로 거른다
        cmd["mode"] = "period";
        cmd["since"] = config["since"].toString();
        cmd["until"] = config["until"].toString();
    }

    if (type == "search") {
        cmd["query"] = config["query"].toString();
    }

    m_backend->log(type + " 수집 시작 → " + target, "info", "bluesky");

    // Send command and wait for completion (can take hours)
    QJsonObject result = sendCommand(cmd, isRunning, 24 * 3600 * 1000);  // 24h timeout

    if (result.contains("gone")) {
        // ★ 없는 계정(r58) — 위 '전체' 와 같다
        const QString g = result["gone"].toString();
        m_backend->noteTrackGone(g);
        m_backend->log(QString("@%1 — %2 · 이 계정은 다음 판부터 한동안 건너뜁니다(대상 목록에 표시)")
                           .arg(target, g == "deleted" ? QStringLiteral("없는 계정") : QStringLiteral("볼 수 없는 계정(") + g + ")"),
                       "warning", "bluesky");
    } else if (result.contains("error")) {
        noteResult(result, type);   // 중지 · 시간 초과여도 그때까지의 새 글 수 · 가장 새 글은 남긴다
        if (result["error"].toString() == QLatin1String("Stopped by user"))
            m_backend->log("중지했습니다 — 엑셀에 담지 못한 글은 다음 판에 다시 받습니다", "warning", "bluesky");   // 데몬은 명령 끝에서야 엑셀을 쓴다
        else
            m_backend->log("오류: " + result["error"].toString(), "error", "bluesky");
    } else {
        noteResult(result, type);
        m_backend->noteTrackReached();   // 대상에 닿았다(r58)
        int count = result["count"].toInt(result["posts"].toInt(0));
        int media = result["media"].toInt(0);
        m_backend->log(QString("완료! %1: %2, Media: %3").arg(type).arg(count).arg(media), "success", "bluesky");
        m_backend->updateStats(count, media, "완료", "bluesky");

        // ★ 진짜 페이지 캡쳐 — 데몬이 만든 Excel에서 post_url 추출 → 브라우저로 방문해서 저장
        if (config["realCapture"].toBool(true) && isRunning) {
            QString shortHandle = target;
            if (shortHandle.endsWith(".bsky.social")) shortHandle.chop(QString(".bsky.social").size());
            QString xlsxName;
            if (type == "posts" || type == "media") xlsxName = shortHandle + "_posts.xlsx";   // media_only 는 위에서 media 로 바꿨다
            else if (type == "replies") xlsxName = shortHandle + "_replies.xlsx";
            else if (type == "likes") xlsxName = shortHandle + "_likes.xlsx";
            else xlsxName.clear();

            if (!xlsxName.isEmpty()) {
                QString xlsxPath = basePath + "/bluesky/" + shortHandle + "/excel/" + xlsxName;
                if (QFile::exists(xlsxPath)) {
                    QString capturesDir = basePath + "/bluesky/" + shortHandle + "/captures";
                    QDir().mkpath(capturesDir);
                    QXlsx::Document doc(xlsxPath);
                    int lastRow = doc.dimension().lastRow();
                    // post_url 컬럼 찾기 (헤더 행에서 검색)
                    int urlCol = 0, hasMediaCol = 0;
                    for (int c = 1; c <= 40; ++c) {
                        QString h = doc.read(1, c).toString().trimmed();
                        if (h == "post_url") urlCol = c;
                        else if (h == "has_media") hasMediaCol = c;
                    }
                    // ★ 화면의 '미디어만' 을 따른다 — 예전엔 읽지 않아 모든 글을 캡처했다(칸이 없는 옛 엑셀은 예전처럼 모두)
                    const bool capMediaOnly = config["realCaptureMode"].toString() == QLatin1String("media") && hasMediaCol > 0;
                    if (urlCol > 0) {
                        m_backend->log(QString("진짜 페이지 캡쳐 시작 — %1행").arg(lastRow - 1), "info", "bluesky");
                        int captured = 0;
                        for (int r = 2; r <= lastRow && isRunning; ++r) {
                            QString postUrl = doc.read(r, urlCol).toString().trimmed();
                            if (postUrl.isEmpty() || !postUrl.contains("bsky.app/profile/")) continue;
                            if (capMediaOnly && doc.read(r, hasMediaCol).toString().trimmed() != QLatin1String("Yes")) continue;
                            // filename = post_id from URL tail
                            QString postId = postUrl.section('/', -1);
                            if (postId.isEmpty()) continue;
                            // Bluesky cookies — public view 기본은 미로그인 OK.
                            //   사용자가 config["cookie"] 입력 시 (UI bsky-cookie 입력칸) → 로그인 상태 캡쳐
                            QList<QNetworkCookie> bskyCookies;
                            QString rawBsCk = config["cookie"].toString();
                            if (!rawBsCk.isEmpty()) {
                                for (const QString &part : rawBsCk.split(';', Qt::SkipEmptyParts)) {
                                    int eq = part.indexOf('=');
                                    if (eq <= 0) continue;
                                    QNetworkCookie c(part.left(eq).trimmed().toUtf8(),
                                                      part.mid(eq + 1).trimmed().toUtf8());
                                    c.setDomain(".bsky.app"); c.setPath("/"); c.setSecure(true);
                                    bskyCookies << c;
                                }
                            }
                            // ★ Bluesky 로그인 체크 — bsky.app은 보통 미로그인도 보이지만
                            //   private/age-gated 게시물은 로그인 필요
                            static const QString bskyLoginCheck = R"JS(
                                (function(){
                                    if (location.pathname.indexOf('/login') === 0) return true;
                                    // post 본문이 있으면 정상 페이지 (bsky.app은 미로그인도 보통 보임)
                                    if (document.querySelector('[data-testid="postThreadItem"], main article, main [role="link"]')) return false;
                                    return !!document.querySelector('input[type="password"]');
                                })()
                            )JS";
                            bool ok = m_backend->captureRealPageCDPLoginAware(
                                postUrl, capturesDir, postId,
                                bskyLoginCheck, "bluesky", 6000, bskyCookies, config);
                            if (ok) captured++;
                        }
                        m_backend->log(QString("진짜 페이지 캡쳐 완료: %1개").arg(captured), "success", "bluesky");
                    }
                }
            }
        }
    }

    // ★ 다운로드 끝났으면 갤러리 자동 생성 (사용자 폴더 root 에 gallery.html)
    {
        QString shortHandle = target;
        if (shortHandle.endsWith(".bsky.social")) shortHandle.chop(QString(".bsky.social").size());
        QString userDir = basePath + "/bluesky/" + shortHandle;
        if (QDir(userDir).exists()) {
            generateMediaGallery(userDir, shortHandle);
        }
    }

    stopDaemon();
}

// ═════════════════════════════════════════════════════════════════════════
// generateMediaGallery — 사용자 폴더 통째 스캔 → gallery.html 생성
//   모든 jpg/png/gif/webp/mp4/webm 그리드. lightbox 클릭. lazy loading.
// ═════════════════════════════════════════════════════════════════════════
void BlueskyCollector::generateMediaGallery(const QString &userDir, const QString &handle)
{
    QStringList imageExts = {"jpg", "jpeg", "png", "gif", "webp", "avif"};
    QStringList videoExts = {"mp4", "webm", "mov", "m4v"};

    struct MediaItem { QString relPath; QString type; QString folder; qint64 size; };
    QList<MediaItem> items;

    QDirIterator it(userDir, QDir::Files | QDir::NoSymLinks, QDirIterator::Subdirectories);
    while (it.hasNext()) {
        QString full = it.next();
        QString rel = QDir(userDir).relativeFilePath(full);
        if (rel.startsWith("gallery") || rel.endsWith(".html") || rel.endsWith(".xlsx")
            || rel.endsWith(".json") || rel.endsWith(".txt") || rel.endsWith(".log")) continue;
        QString ext = QFileInfo(full).suffix().toLower();
        QString type;
        if (imageExts.contains(ext)) type = "image";
        else if (videoExts.contains(ext)) type = "video";
        else continue;
        MediaItem mi;
        mi.relPath = rel;
        mi.type = type;
        mi.folder = QFileInfo(rel).path();
        mi.size = QFileInfo(full).size();
        items.append(mi);
    }

    if (items.isEmpty()) {
        m_backend->log("🖼 갤러리: 미디어 없음 — 생성 안 함", "info", "bluesky");
        return;
    }

    // 폴더별 그룹 (replies / posts / likes 등)
    QMap<QString, QList<MediaItem>> grouped;
    for (const auto &mi : items) grouped[mi.folder].append(mi);

    QString galleryPath = userDir + "/gallery.html";
    QFile f(galleryPath);
    if (!f.open(QIODevice::WriteOnly | QIODevice::Truncate)) {
        m_backend->log(QString("🖼 갤러리 생성 실패: %1").arg(galleryPath), "warning", "bluesky");
        return;
    }

    QString html;
    html += "<!DOCTYPE html><html><head><meta charset=utf-8>";
    html += "<title>Bluesky 미디어 갤러리 — @" + handle.toHtmlEscaped() + "</title>";
    html += "<meta name=viewport content='width=device-width,initial-scale=1'>";
    html += R"(<style>
        body{font-family:-apple-system,BlinkMacSystemFont,system-ui,sans-serif;background:#0e0e10;color:#e7e7ea;margin:0;padding:20px;}
        h1{font-size:20px;margin:0 0 8px;color:#7c5cff;}
        .meta{color:#888;font-size:13px;margin-bottom:24px;}
        .group{margin-bottom:32px;}
        .group-title{font-size:15px;color:#bbb;margin:16px 0 10px;border-bottom:1px solid #2a2a30;padding-bottom:6px;}
        .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:8px;}
        .item{position:relative;background:#1a1a1d;border-radius:6px;overflow:hidden;cursor:pointer;aspect-ratio:1;}
        .item img,.item video{width:100%;height:100%;object-fit:cover;display:block;}
        .item:hover{outline:2px solid #7c5cff;}
        .badge{position:absolute;top:4px;right:4px;background:rgba(0,0,0,0.7);color:#fff;font-size:10px;padding:2px 6px;border-radius:3px;}
        .lightbox{display:none;position:fixed;inset:0;background:rgba(0,0,0,0.95);z-index:9999;align-items:center;justify-content:center;padding:20px;cursor:zoom-out;}
        .lightbox.show{display:flex;}
        .lightbox img,.lightbox video{max-width:95vw;max-height:95vh;object-fit:contain;}
        .nav{position:fixed;top:20px;right:20px;display:flex;gap:8px;}
        .nav button{background:rgba(124,92,255,0.2);color:#7c5cff;border:1px solid #7c5cff44;padding:6px 12px;border-radius:6px;cursor:pointer;font-size:12px;}
        .nav button:hover{background:rgba(124,92,255,0.4);}
        #filter input{background:#1a1a1d;color:#fff;border:1px solid #333;padding:6px 10px;border-radius:6px;width:240px;font-size:13px;}
    </style></head><body>)";
    html += "<h1>🦋 Bluesky 미디어 갤러리 — @" + handle.toHtmlEscaped() + "</h1>";
    html += QString("<div class=meta>미디어 %1개 · %2 그룹 · 생성 %3</div>")
        .arg(items.size()).arg(grouped.size()).arg(Common::jstNow().toString());
    html += "<div class=nav><div id=filter><input type=text id=q placeholder='파일명 검색...' oninput='filterItems()'></div></div>";

    int totalIdx = 0;
    for (auto it = grouped.constBegin(); it != grouped.constEnd(); ++it) {
        const QString &folder = it.key();
        const QList<MediaItem> &list = it.value();
        html += "<div class=group>";
        html += QString("<div class=group-title>📁 %1 (%2개)</div>").arg(folder.toHtmlEscaped()).arg(list.size());
        html += "<div class=grid>";
        for (const auto &mi : list) {
            QString relEsc = mi.relPath.toHtmlEscaped();
            QString fileEsc = QFileInfo(mi.relPath).fileName().toHtmlEscaped();
            QString sizeStr = mi.size > 1024 * 1024
                ? QString::number(mi.size / 1024.0 / 1024.0, 'f', 1) + "M"
                : QString::number(mi.size / 1024) + "K";
            if (mi.type == "image") {
                html += QString("<div class=item data-name='%1' onclick='openLb(%2)'>")
                    .arg(fileEsc).arg(totalIdx);
                html += QString("<img loading=lazy src='%1' alt=''>").arg(relEsc);
                html += QString("<span class=badge>%1</span></div>").arg(sizeStr);
            } else {
                html += QString("<div class=item data-name='%1' onclick='openLb(%2)'>")
                    .arg(fileEsc).arg(totalIdx);
                html += QString("<video preload=metadata muted src='%1'></video>").arg(relEsc);
                html += QString("<span class=badge>🎬 %1</span></div>").arg(sizeStr);
            }
            totalIdx++;
        }
        html += "</div></div>";
    }

    // Lightbox + JS
    html += R"(<div class=lightbox id=lb onclick='closeLb()'><div id=lbInner></div></div><script>
        const items=[)";
    bool first = true;
    for (auto it = grouped.constBegin(); it != grouped.constEnd(); ++it) {
        for (const auto &mi : it.value()) {
            if (!first) html += ",";
            html += QString("{path:'%1',type:'%2'}")
                .arg(mi.relPath.toHtmlEscaped().replace("'", "\\'"))
                .arg(mi.type);
            first = false;
        }
    }
    html += R"(];
        let cur=0;
        function openLb(i){cur=i;render();document.getElementById('lb').classList.add('show');}
        function closeLb(){document.getElementById('lb').classList.remove('show');document.getElementById('lbInner').innerHTML='';}
        function render(){
            const m=items[cur];
            const el=document.getElementById('lbInner');
            if(m.type==='image') el.innerHTML='<img src="'+m.path+'">';
            else el.innerHTML='<video src="'+m.path+'" autoplay controls></video>';
        }
        document.addEventListener('keydown',e=>{
            if(!document.getElementById('lb').classList.contains('show'))return;
            if(e.key==='Escape')closeLb();
            if(e.key==='ArrowRight'){cur=(cur+1)%items.length;render();}
            if(e.key==='ArrowLeft'){cur=(cur-1+items.length)%items.length;render();}
        });
        function filterItems(){
            const q=document.getElementById('q').value.toLowerCase();
            document.querySelectorAll('.item').forEach(el=>{
                el.style.display=(el.dataset.name||'').toLowerCase().includes(q)?'':'none';
            });
        }
    </script></body></html>)";
    f.write(html.toUtf8());
    f.close();
    m_backend->log(QString("🖼 갤러리 생성: %1 (미디어 %2개)").arg(galleryPath).arg(items.size()),
                   "success", "bluesky");
}
