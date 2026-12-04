#pragma once

#include <QObject>
#include <QString>
#include <QMap>
#include <QJsonObject>
#include <QJsonArray>
#include <QMutex>
#include <QSemaphore>
#include <QNetworkCookie>
#include <QHash>
#include <QSet>
#include <QThread>
#include <QPointer>
#include <atomic>
#include <functional>
#include <memory>

class MainWindow;
class Config;
class TwitterCollector;
class BlueskyCollector;
class SiteCrawler;
class RealChromeCrawler;
class HttpClient;
class QTimer;
class QProcess;
class WebDavUploader;
class TerminalWindow;

class HanishikiBackend : public QObject
{
    Q_OBJECT

public:
    explicit HanishikiBackend(MainWindow *window, QObject *parent = nullptr);
    ~HanishikiBackend() override;

    Config *config() const { return m_config; }

    // Thread-safe JS execution
    void runJs(const QString &js);
    // 모든 창에 — '되풀이해도 결과가 같은' 화면 갱신 전용.
    void runJsAll(const QString &js);
    void log(const QString &message, const QString &type = "info", const QString &platform = QString());
    void updateStats(int posts, int media, const QString &status, const QString &platform = QString());
    // 수집 종료 후 로그 꼬리에서 오류 다발 감지 시 로컬 LLM 진단 (SelfRepair 연동)
    void llmDiagnoseIfBroken(const QString &platformName, const QString &trackKey);
    // 자가진단 보고서 전문을 화면(설정 → 유지보수 → 자가진단)으로 — JSON 으로 감싸서 넘긴다
    void pushSelfDiagnosisReport(const QString &report);
    // 수집 종료 시 UI 시작/정지 버튼 동기화 통지 (CollectionGuard 소멸자에서 호출)
    void notifyCollectionEnded(const QString &platform);

    // 단일 스페이스 URL 을 outDir 에 yt-dlp 로 다운로드(스페이스 자동탐지에서도 재사용). 성공 시 true.
    //   running: 중지 판단용 실행 플래그(병렬 트랙 flag). nullptr 이면 platformRunning("twitter") 사용.
    bool downloadSpaceUrl(const QString &url, const QString &outDir,
                          const std::atomic<bool> *running = nullptr);

signals:
    void jsSignal(const QString &js);
    // ★ '모든 창' 용 통로. jsSignal 과 나눈 이유는 아래 runJsAll 주석 참고.
    void jsAllSignal(const QString &js);
    void logSignal(const QString &message, const QString &type, const QString &platform);

public slots:
    // Config
    void loadConfig();
    void saveConfig(const QString &configJson);
    void saveFormData(const QString &formJson);
    void loadFormData();

    // 로컬 AI (자가진단 LLM) — 번들 llama-server 수동 제어 (설정 탭 토글)
    // AI 대상을 정하는 세 함수 — 8737 을 직접 쓰지 말고 반드시 이것을 쓴다.
    QString llmBase() const;                         // 로컬이면 127.0.0.1:8737, 온라인이면 사용자 기준 URL
    QMap<QString, QString> llmHeaders() const;       // 온라인일 때만 Authorization
    QString llmOnlineModel() const;                  // 온라인일 때 사용자가 고른 모델명

    // AI 방식 — 로컬(번들) / 온라인(OpenAI 호환 API)
    void setAiMode(const QString &mode);                                  // "local" | "online"
    void setAiOnlineConfig(const QString &baseUrl, const QString &apiKey, const QString &model);
    void getAiConfig();                                                   // JS onAiConfig(json) — 키는 안 보낸다
    void testAiOnline();                                                  // JS onAiTestResult(ok, msg)

    void startLocalLlm(const QString &modelHint);  // 번들 모델 기동 (modelHint=파일 부분일치)
    void stopLocalLlm();
    bool killLlmOnPort();   // 8737 을 문 llama-server 정리(고아 포함)                            // 우리가 띄운 서버 종료
    void getLlmStatus();                            // JS onLlmStatus(json) 로 상태·모델목록 통지
    QString appStateBrief() const;   // 대화에 넘길 앱 설정 요약(진단서엔 없는 것)
public:   // ↓ 슬롯이 아니다(moc 가 구조체를 슬롯 구역에서 받지 않는다)
    // ★ 최근 오류·경고를 모아 두고, 알려진 원인에 맞춰 진단한다(수리 도우미의 눈).
    //   예전엔 AI 가 받는 상태에 '무엇이 실패했는지' 가 하나도 없었다 — "기능 고쳐" 에
    //   "도움이 필요하면 말씀해 주세요" 로만 답할 수밖에 없었다.
    struct RecentProblem { qint64 at; QString platform; QString type; QString msg; };
    struct Finding { QString platform; QString cause; QString advice; QString action; QString sample; int count = 0; qint64 last = 0; };
    QList<Finding> diagnoseProblems(qint64 withinMs, const QString &onlyPlatform = QString()) const;
    QString problemsDigest(qint64 withinMs) const;
public slots:
    void llmChat(const QString &historyJson);       // 로컬 AI 와 대화(수리 도우미) — JS onLlmReply(text)
    void openLlmTerminal();                          // ハニワ를 Terminal.app 대화형 REPL 로 띄움
    void winStartMove();                             // 상단 띠 드래그 → 창 이동(네이티브 스냅 유지)
    void setDragHover(bool on);                      // 마우스가 '끌 수 있는 곳' 위에 있나 — 누르는 순간 창 서버에 맡길지 정한다
    // 고침 꾸러미(1단계 — 데이터만): 공개 저장소 hotfix-mac 브랜치에서 질의 번호·응답 이름 별명·수리 규칙을 받는다
    void checkHotfixNow();                           // '지금 확인' — JS onHotfixStatus(json)
    void setHotfixAuto(bool on);                     // 켤 때와 12시간마다 스스로 확인할지
    void getHotfixStatus();                          // JS onHotfixStatus(json)
    void resetHotfixTools();                         // 받은 파이썬 도우미를 버리고 앱에 든 것으로 되돌린다
    void setDragRegions(const QString &key, const QString &json); // 끌 자리(사이드바·위쪽 띠)와 그 안 단추 자리 — CSS 픽셀 사각형
    void setUiScaleMode(const QString &mode);        // 설정 '창 크기를 바꿀 때' — "layout" / "both"(기본) / "scale"
    void setWindowChrome(bool dark);                 // 웹 테마 토글 → 네이티브 창 색/외관 동기화(타이틀바 띠 숨김)
    void setLlmModel(const QString &hint);           // 드롭다운 선택 모델 기억 (자동기동 경로가 이걸 사용)
    void autoRepair();                               // AI 가 자가진단→수리동작을 스스로 판단해 자동 실행

    // ── 산출물 보관함 (수집해 둔 파일을 색인해 두고 질문으로 찾는다) ──────────
    void archiveStatus();                            // JS onArchiveStatus(json) — 색인 규모·AI 상태
    void archiveIndex(const QString &root);          // 색인 만들기/갱신 (증분). 진행은 onArchiveProgress
    void archiveIndexCancel();                       // 진행 중인 색인 중단

    // 보관물 대조 — 예전에 남긴 기록(manifest·해시)과 지금 디스크를 견준다.
    //   record=true 면 해시를 새로(또는 바뀐 것만) 남긴다. false 면 대조만 한다.
    //   해시가 없으면 파일 수·크기만 본다 — 그것만으로도 '사라짐·잘림' 은 잡힌다.
    void archiveVerify(const QString &root, bool record);
    void archiveAsk(const QString &question);        // 질문 → JS onArchiveAnswer(json)
    void setSearchKey(const QString &key);           // 웹 검색 API 키(Brave) 저장 — 읽기전용 인터넷 검색용
    void setLlmUseWeb(bool on);                       // AI 답변 시 웹 검색 참고 on/off (읽기전용)
    void getScriptSource(const QString &name);       // 편집가능 스크립트 원문 → JS onScriptSource
    void aiPatchScript(const QString &name, const QString &newContent); // 백업→적용→문법검증→실패시 원복
    void revertScript(const QString &name);          // AI override 삭제 → 번들 원본 복원
    void aiFixScript(const QString &name, const QString &problem);      // AI 가 스크립트 읽고 고쳐 적용(안전)

    // Check if any collection is running
    bool isAnyRunning() const;

    // 정리하기 — 받은 파일을 대상마다 정한 곳으로 '따로' 모은다(tools/organize.py, 원본은 그대로).
    //   rulesJson = {"rules":[…], "captures":bool}. 진행은 화면 organizeEvent(줄 JSON)로 간다.
    void organizeRun(const QString &rulesJson);
    void organizeStop();
    void organizeBrowse(const QString &fieldId);   // 폴더를 골라 화면의 그 칸에(setOrganizeField)
    // 대상 목록 '팔로잉에서 가져오기' — 한 사람의 팔로잉(아이디 · 이름)만 모아 화면 onFollowList(json)로.
    //   configJson = 그 탭의 수집 설정(buildBatchConfig) + target(누구의) + max. 받는 파일은 없다.
    void listFollowing(const QString &configJson);
    void followListStop();

    // Navigation
    void browsePath(const QString &platform);
    void openFolder(const QString &path);
    void pasteToField(const QString &fieldId);
    void pasteClipboard();

    // External windows (kept for backward compat, now no-ops)
    void openYoutubeWindow();
    void openDiscordWindow();
    void openInstagramWindow();

    // ★ 로그인 대기 — captureRealPageCDPLoginAware가 GUI에 알림 보내고 대기.
    //   사용자가 Chrome에서 로그인 푼 다음 GUI '확인' 누르면 이 슬롯 호출 → 진행 재개.
    void confirmLoginDone(const QString &platform);

    // Collection
    void startCollection(const QString &configJson);
    void stopCollection(const QString &platformName);
    void checkNewPosts(const QString &platformName);

    // YouTube
    void startYoutube(const QString &configJson);
    void stopYoutube();
    void analyzeYoutube(const QString &url);

    // 니코니코동화(니코동) — yt-dlp 파이프라인 재사용
    void startNiconico(const QString &configJson);
    void stopNiconico();

    // Log
    void showLog(const QString &message);

    // Trad (steganography: hide files in PNG)
    void startTrad(const QString &configJson);
    void extractTrad(const QString &configJson);
    void stopTrad();
    void selectTradFiles();
    void selectTradFolder();
    void selectTradCover();
    void getTradCoverBase64();

    // Settings
    void setTempDir(const QString &path);
    void browseTempDir();

    // 보조 저장 경로 (대용량 다운 자동 분산)
    void browseSecondaryPath();
    void getFreeSpaceGB(const QString &path);

    // Browser (crawl embedded browser)
    void showBrowser(bool show);
    void browserNavigate(const QString &url);
    void browserBack();
    void browserForward();
    void browserRefresh();
    void browserStop();
    void downloadPageMedia(const QString &configJson);
    void crawlerContinueAfterLogin();  // 크롤러 로그인 대기 상태 해제

    // System / Maintenance
    void getSystemInfo();          // 모듈 버전, 디스크 경로, 라이브러리 정보 등
    void updateModules();          // pip upgrade bundled packages
    void upgradePython();          // Python 최신 버전 다운로드 + 재설치
    void repairPython();           // Python 환경 깨졌을 때 자동 복구
    void refreshTwitterTokens();   // Chrome 쿠키에서 토큰 자동 추출
    void refreshInstagramSession(); // Chrome 쿠키에서 Instagram sessionid 자동 추출
    void refreshPixivSession();     // Chrome 쿠키에서 Pixiv PHPSESSID 자동 추출
    void refreshDiscordToken();     // Chrome Local Storage에서 Discord 토큰 자동 추출
    void refreshTumblrCookie();     // Chrome 쿠키에서 Tumblr 세션 자동 추출
    void refreshSpinSpinCookie();   // Chrome 쿠키에서 SpinSpin 세션 자동 추출
    void refreshAskedCookie();      // Chrome 쿠키에서 Asked 세션 자동 추출
    void refreshAllTokens();        // 전체 플랫폼 토큰 자동 갱신
    // 범용: 특정 도메인의 모든 쿠키 추출 → fieldId에 주입
    void refreshDomainCookies(const QString &domain, const QString &fieldId,
                              const QString &platform, const QString &label,
                              const QString &busyJsFn = QString());
    QString extractInstagramSessionSync(); // 동기 방식 세션 추출 (수집 중 401 자동 갱신용)
    void writeStartupLog();        // 앱 시작 시 상세 로그 기록

    // 内閣会 — 지정 사용자 신글 자동 감지/다운로드 (Twitter/Bluesky/Tumblr 공식 API)
    void startNaikakukai(const QString &configJson);
    void stopNaikakukai();
    void setNaikakukaiOptions(const QString &json);   // 도는 内閣会에 다음 폴링부터 — {options, watches}(감시 대상의 options 만 맞춘다)
    bool isNaikakukaiRunning() const { return m_naikakukaiRunning; }

    // 시스템 알림 (macOS osascript display notification — 다른 앱 쓰는 중에도 알림 옴)
    void showSystemNotification(const QString &title, const QString &body);

    // 디버그 진단 — 설정 탭에서 호출
    // ── 프록시(VPN) — 이름 붙은 프로필(윈도우 MiyoBackend 와 같은 이름·같은 모양) ──
    Q_INVOKABLE void getProxyProfiles();                       // JS onProxyProfiles(list) — 비밀번호는 hasPass 만
    Q_INVOKABLE void setProxyProfiles(const QString &json);    // 목록 저장(빈 비밀번호 = 안 바꿈)
    Q_INVOKABLE void testProxyProfile(const QString &json);    // 한 개를 실제로 나가 보고 JS onProxyTest(ok, detail)
    // 계정 ↔ 프록시 — 여기서 저장하고 모든 창의 accounts 를 맞춘다(JS onAccountProxy). handle 로 같은 계정인지 본다.
    Q_INVOKABLE void setAccountProxy(const QString &platform, int index, const QString &handle, const QString &name);
    // 화면의 테마 토큰({dark, bg, text, accent …}) — 앱 안 터미널 창이 같은 색으로 칠한다(라이트·다크 바꿀 때마다)
    Q_INVOKABLE void setUiPalette(const QString &json);
    // 옛 트위터 보기 — <저장 경로>/twitter 아래 받아 둔 계정을 예전 트위터 모양 페이지로 만들고 연다
    Q_INVOKABLE void openTwitterViewer(const QString &savePath);
    void buildTwitterViewer(const QString &savePath, bool openWhenDone);   // 어느 스레드에서든
    Q_INVOKABLE void testProxy();          // 앱·데몬 두 갈래가 어떤 IP 로 나가는지 로그로(프로필 없이 = 직접 연결)

    Q_INVOKABLE void getAppInfo();                   // JS onAppInfo(json) — 이름/판/만든 곳
    Q_INVOKABLE void getDiagnosticInfo();
    Q_INVOKABLE void killZombieChromes();
    // ★ crash 로그 폴더 — 경로는 백엔드가 OS 에 맞춰 정한다(index.html 에 경로를 박지 않는다)
    Q_INVOKABLE void openDiagnosticsFolder();
    // ★ 자가진단 (설정 → 유지보수) — SelfRepair 보고서를 화면으로 끌어낸다
    Q_INVOKABLE void runSelfDiagnosis();         // 지금 검사 (백그라운드 1~2분, 끝나면 onSelfDiagnosisReport)
    Q_INVOKABLE void loadLastSelfDiagnosis();    // 마지막 보고서를 다시 띄운다 (창이 붙을 때)
    Q_INVOKABLE void openSelfDiagnosisFolder();  // AppData/selfrepair 폴더 열기

    // ★ WebDAV NAS 업로드 (Synology 등)
    Q_INVOKABLE void setWebDavConfig(const QString &url, const QString &user, const QString &pass, bool enabled);
    // NAS 업로드 설정 — 주소가 https:// 면 WebDAV, sftp:// 면 SFTP.
    Q_INVOKABLE void setNasConfig(const QString &url, const QString &user, const QString &pass,
                                  const QString &keyFile, bool enabled);
    Q_INVOKABLE void testWebDavConnection();
    // SFTP 연결 확인(rclone). UI 슬롯이 아니라 위에서 스킴을 보고 갈라져 불린다.
    void testSftpConnection(const QString &url, const QString &user, const QString &pass);
    // NAS 파일시스템이 유닉스(ext4/Btrfs)면 true — 특수문자 원문 보존.
    // false(기본)면 윈도우 호환(전각 치환)으로 NTFS·exFAT·윈도우 NAS 에서도 저장된다.
    Q_INVOKABLE void setUnixFilenames(bool on);
    // ★ 시간이 지나면 바뀌는 외부 서비스 상수(X 의 GraphQL query ID·Bearer 등)를 재빌드 없이 교체.
    //   ハニワ(로컬 AI)가 수집 실패를 진단해 스스로 갱신할 수 있는 지점이기도 하다.
    Q_INVOKABLE void setApiOverride(const QString &key, const QString &value);
    Q_INVOKABLE void getApiOverrides();      // JS onApiOverrides(json, path)
    Q_INVOKABLE void openApiOverridesFile(); // 파일을 직접 편집하도록 열기
    void enqueueWebDavUpload(const QString &localPath);  // 캡쳐/다운로드 직후 자동 호출

    // ★ Finder 에 WebDAV 마운트 — macOS AppleScript "mount volume" 사용
    //   마운트되면 /Volumes/<공유폴더> 가 생기고 Finder 사이드바에 뜸.
    //   저장 경로를 그 폴더로 지정해 두면 다운로드가 NAS 로 직행.
    //   사용자에게 권한 거부 없음 (Finder 가 OS 차원에서 처리).
    Q_INVOKABLE void mountWebDavInFinder();
    Q_INVOKABLE void openUrl(const QString &url);   // 안내문 링크 → 기본 브라우저 (http/https 만)
    Q_INVOKABLE void openSecurityPrefs();  // 권한 거부 시 시스템 설정 열기

    // ★ 마운트된 볼륨 목록 — JS UI에 NAS/외장 드롭다운 옵션 채움
    //   결과: window.onMountedVolumes([{path, name, isNetwork}, ...]) 콜백
    Q_INVOKABLE void listMountedVolumes();

    // (옛 NAS 버튼/dialog — 호환 위해 남김, UI 에서 더 이상 노출 안 됨)
    Q_INVOKABLE void pickMountedVolume(const QString &targetInputId);
    Q_INVOKABLE void setAllPathsToNas();

    // ★ 저장 모드 변경 — "local" (각 플랫폼 직접 지정) / "nas" / "external"
    //   nas/external: 마운트된 볼륨 선택 dialog → 모든 플랫폼 input 일괄 변경 + 숨김
    //   local: 입력란 복원, 사용자 직접 지정
    Q_INVOKABLE void setStorageMode(const QString &mode);

    // ★ NAS 자동 백업 — 로컬 다운로드 완료 후 NAS 마운트 폴더로 cp
    Q_INVOKABLE void setBackupConfig(bool enabled, const QString &path);
    Q_INVOKABLE void pickBackupPath();
    Q_INVOKABLE void testBackup();
    void enqueueBackup(const QString &localPath);
    // ★ 모든 플랫폼 다운로드 폴더 → NAS 로 전체 재sync (수집 끝나고 안전 확인용)
    //   각 platform 의 user-path 의 모든 파일을 idempotent cp (이미 있는 거 skip)
    Q_INVOKABLE void resyncAllFoldersToBackup();
    // ★ 지금 백업 — 백업 toggle off 여도 1회성 즉시 전체 백업.
    //   경로 미설정 시 자동으로 pickBackupPath() 띄움 (사용자 선택 후 진행).
    // 원격 백업 — 마운트 없이 URL 로 직접 업로드(WebDAV/FTP/SFTP/S3). 이어올리기 내장.
    Q_INVOKABLE void startRemoteBackup(const QString &configJson);
    Q_INVOKABLE void stopRemoteBackup();
    Q_INVOKABLE void pickRemoteBackupSrc();  // 소스 폴더 선택 → rbk-src 필드 채움
    Q_INVOKABLE void backupNow();
    // ★ 백업 중지 — 진행 중인 모든 워커 즉시 중단 (다음 파일 pick 안 함 + 활성 cp 강제 kill)
    Q_INVOKABLE void stopBackup();
    // ★ Config 내보내기 / 불러오기 — 사용자 입력 정보 (accounts/tokens/paths/forms) 통째 JSON
    Q_INVOKABLE void exportConfig();
    Q_INVOKABLE void importConfig();
    // ★ rclone 백업 — WebDAV / SFTP / S3 / Google Drive 등 50+ protocol 빠른 전송 (mountainduck 호환)
    //   사용자의 WebDAV creds 사용해서 rclone copy 호출 → 8 parallel transfers + HTTP/2 + checksum
    //   false = 스레드를 띄우기 전에 그만뒀다(바이너리 · 자격증명 · conf) — 마무리는 부른 쪽 몫이다.
    //   url = 올릴 서버 주소(지금 백업은 백업 폴더가 놓인 마운트의 주소), destSubPath = 그 안의 폴더.
    bool runRcloneBackup(const QString &url, const QStringList &srcDirs, const QString &destSubPath);
    // ★ 수집 옵션 dump — 사용자가 체크한 옵션 / 입력값 모두 로그에 기록 (디버깅/재현)
    void logCollectionOptions(const QJsonObject &config, const QString &platform);
    // ★ 다운로드 manifest — 폴더 안 모든 파일 통계 (개수 / 사이즈 / 확장자별) JSON + TXT 생성
    //   각 plat 수집 끝나면 자동 호출 — 무결성 검증 + 추후 확인 용
    void writeDownloadManifest(const QString &dir, const QString &platform);

    // ★ 이메일 알림 감시 → 매치 시 内閣会 즉시 실행
    //   30초 간격 IMAP 폴링. 새 메일이 from/subject 필터 매치하면 naikakukaiTick() 트리거.
    Q_INVOKABLE void startEmailWatch(const QString &server, int port,
                                     const QString &user, const QString &pass,
                                     const QString &filterFrom, const QString &filterSubject);
    Q_INVOKABLE void stopEmailWatch();
    Q_INVOKABLE void testEmailWatch();  // 1회 즉시 체크

private slots:
    void executeJsMainThread(const QString &js);
    void executeJsAllWindows(const QString &js);
    void appendLogMainThread(const QString &message, const QString &type, const QString &platform);

public:   // ↓ 슬롯도 Q_INVOKABLE 도 아니다 — QWebChannel 은 이것들을 화면에 내보이지 않는다.
    // 프록시 도우미 — 비밀번호를 담아 돌려주므로 화면에서 부를 수 없어야 한다(HanishikiBackend.cpp 설명).
    //   public 인 까닭: TwitterCollector 가 계정을 돌릴 때(switchToAccount) 이름 → 프로필을 풀어야 한다.
    QString proxyUrl(const QJsonObject &p, bool withCredentials = true) const;
    QJsonObject proxyForAccount(const QJsonObject &account) const;
    // 수집이 끝난 뒤에도 이어 도는 일 — 자동 정리(organizeRun) · 백업 대기열 비우기(backupWorker),
    //   그리고 손으로 시작한 백업(지금 백업 · rclone · 원격, holdAwakeForBackup).
    //   이것이 도는 동안 MainWindow::releaseAwake 는 맥을 놓지 않는다(화면은 놓는다).
    bool isAfterWorkRunning() const {
        return m_organizeRunning.load() || m_backupBusy.load() > 0 || m_manualBackupBusy.load() > 0;
    }
private:
    // 손으로 시작한 백업 스레드가 끝날 때까지 맥을 붙든다 — t->start() 바로 앞에서 메인 스레드가 부른다.
    void holdAwakeForBackup(QThread *t);

    MainWindow *m_window;
    Config *m_config;
    mutable QMutex m_recentMutex;                 // 최근 오류·경고(수리 도우미용)
    QList<RecentProblem> m_recentProblems;
    QHash<QString, qint64> m_repairRanAt;          // 수리 도우미가 마지막으로 한 수리(되풀이 대신 다음 단계로)
    HttpClient *m_http;
    // ★ 중지 플래그 — 왜 이렇게 생겼나.
    //   예전에는 QMap<QString,bool> 하나였고, m_runningMutex 로 지킨다고 적혀 있었다.
    //   그런데 실제로 뮤텍스를 잡는 곳은 몇 군데뿐이고, 수집기 8개(twitter·bluesky·
    //   discord·instagram·pixiv·fanbox·spinspin·crawl)는 워커 스레드에서 맵을 맨손으로
    //   읽고 썼다. 한쪽만 잠그는 자물쇠는 잠그지 않은 것과 같다. 결과는 두 가지였다.
    //     · 중지가 안 먹는다 — 평범한 bool 을 동기화 없이 돌려 읽으면 최적화가 값을
    //       레지스터에 올려 둘 수 있어, 워커가 바뀐 값을 영영 못 본다.
    //     · 병렬 수집에서 죽는다 — 워커가 m_isRunning[새키]=true 로 노드를 끼워 넣는
    //       동안 GUI 스레드가 같은 맵을 순회한다(stopCollection·완료 콜백).
    //   또 하나, HttpClient 와 수집기에 &m_isRunning[키] 로 '맵 노드의 주소' 를 넘겼다.
    //   맵이 바뀌어도 노드 주소가 살아 있기를 기대하는 코드였다.
    //   → 값을 맵 노드에 두지 않는다. 키마다 shared_ptr 로 원자 플래그를 따로 두고,
    //     맵에는 그 포인터만 담는다. 맵이 커지든 줄든 플래그는 제자리에 살아 있고,
    //     읽고 쓰는 것은 std::atomic 이라 스레드 사이에서 반드시 보인다.
    mutable QMap<QString, std::shared_ptr<std::atomic<bool>>> m_runFlags;
    QMap<QString, bool> m_stopRequested;  // 사용자가 명시적으로 중지 버튼을 눌렀는지 추적
    mutable QMutex m_runningMutex;  // m_runFlags(맵 구조) 보호. 플래그 값 자체는 atomic.
    QMutex m_realCaptureMutex;       // captureRealTweetPage 직렬화 (브라우저 단일 인스턴스)
    bool m_realCaptureCookiesInjected = false;  // 첫 캡쳐 시 한 번만 쿠키 주입
    // 병렬 다중대상에서 워커 스레드가 자기 trackKey("twitter#0", "twitter#1", ...)를
    // 등록 → log/writeTerminalLog가 현재 스레드의 trackKey로 라우팅 → 각 터미널이
    // 자기 대상 로그만 표시.
    QHash<Qt::HANDLE, QString> m_threadTrackKey;
    mutable QMutex m_threadTrackKeyMutex;
public:
    void setThreadTrackKey(const QString &trackKey);
    void clearThreadTrackKey();
    QString currentThreadTrackKey() const;
    // ── 대상 하나의 이번 판 결과(사용자 2026-10-24 — 대상이 수백 개일 때: 오류 난 것만 다시 · 뜸한 계정은 덜 자주).
    //   수집기가 작업 스레드에서 알리고, 그 대상(병렬 트랙)이 끝나면 화면의 대상 목록에 한 번 보낸다(_tlTrackEnd).
    //   병렬 트랙이 아닌 판(단일 · 内閣会)은 대상 목록에 적을 곳이 없어 모으지 않는다.
    void noteTrackFresh(int newPosts);          // 이번 판에 새로 받은 글 수 — 더한다
    void noteTrackNewest(qint64 msSinceEpoch);  // 그 계정의 가장 새 글 시각 — 큰 것을 둔다
    void noteTrackEarlyStop(int knownStreak);
    void noteCollectionFatal();                 // 하위 수집이 통째로 실패했다(공용 m_collectionErrorCount + 이 트랙의 fatal)   // 이미 받은 글이 이어져 일찍 멈췄다
    // 대상 계정이 그 플랫폼에 '없다' 고 확실히 답했다(r58 — deleted · suspended · deactivated …). 대상 목록이 표시하고 한동안 건너뛴다.
    //   네트워크 · 로그인 · 서버 오류로 못 찾은 것에는 부르지 않는다. 内閣会 판이면 그 감시 항목에도 적는다.
    void noteTrackGone(const QString &reason);
    // 대상 계정에 닿았다(찾았다 · 받았다) — '없는 계정' 표시는 이것이 있는 판에서만 걷는다(검토 r58: 멈춤 · 프록시 없음 등
    //   대상을 보지도 못한 판이 표시를 지우지 않게).
    void noteTrackReached();
private:
    struct TrackMeta { int errors = 0; int fatal = 0; int fresh = 0; bool freshKnown = false; qint64 newest = 0; int early = 0; QString gone; bool reached = false; };
    QHash<QString, TrackMeta> m_trackMeta;      // 트랙 키("twitter#3") → 이번 판 결과
    QMutex m_trackMetaMutex;
private:
    std::atomic<bool> m_tradCancelled{false};
    std::atomic<bool> m_pythonBusy{false};    // Python 환경 작업 중 (업그레이드/복구/업데이트 동시 방지)
    QString resolveLlmModel(const QString &modelHint) const;  // 힌트 → 실제 모델 파일명
    QString m_llmRunningModel;               // 지금 떠 있는 서버가 물고 있는 모델 파일명
    QProcess *m_llmProc = nullptr;            // 설정에서 켠 번들 로컬 LLM(llama-server) 프로세스
    QString m_llmModelHint;                   // 드롭다운에서 고른 모델(부분일치). 자동기동 시 이 모델을 씀.
    QProcess *m_archiveProc = nullptr;        // 산출물 색인 진행 중인 프로세스(중단용)
    std::atomic<bool> m_autoRepairBusy{false};// AI 자동 수리 중복 실행 방지
    QString m_searchKey;                      // 웹 검색 API 키(Brave). 없으면 검색 비활성.
    std::atomic<bool> m_llmUseWeb{false};     // AI 답변 시 웹 검색 참고 여부(읽기전용)
    std::atomic<bool> m_scriptFixBusy{false}; // AI 스크립트 수리 중복 방지
    bool applyScriptPatchImpl(const QString &name, const QString &newContent, QString &err); // 백업·검증·원복
    QString aiRewriteScriptSync(const QString &name, const QString &problem); // AI 가 스크립트 전체 재작성(동기, 워커스레드 전용)
    void resealBundleAfterInstall(const QString &why);  // 앱 내부(번들) 설치 후 codesign 봉인 자동 복구

    // 쓰레드 안전 중지 플래그 접근 — 맵을 직접 만지는 코드는 이제 없어야 한다.
    //   runFlag() 는 없으면 만들어서 준다. HttpClient·수집기에 넘길 '죽지 않는'
    //   포인터가 필요한 자리에서 쓴다.
    std::shared_ptr<std::atomic<bool>> runFlag(const QString &key) const {
        QMutexLocker lock(&m_runningMutex);
        auto it = m_runFlags.find(key);
        if (it == m_runFlags.end())
            it = m_runFlags.insert(key, std::make_shared<std::atomic<bool>>(false));
        return it.value();
    }
    bool platformRunning(const QString &p, bool dflt = false) const {
        QMutexLocker lock(&m_runningMutex);
        auto it = m_runFlags.constFind(p);
        return it == m_runFlags.constEnd() ? dflt : it.value()->load();
    }
    void setPlatformRunning(const QString &p, bool v) {
        QMutexLocker lock(&m_runningMutex);
        auto it = m_runFlags.find(p);
        if (it == m_runFlags.end()) m_runFlags.insert(p, std::make_shared<std::atomic<bool>>(v));
        else it.value()->store(v);
    }
    bool platformKnown(const QString &p) const {
        QMutexLocker lock(&m_runningMutex);
        return m_runFlags.contains(p);
    }
    // 순회가 필요한 곳은 맵을 빌려 주지 않고 키 목록만 복사해 준다.
    // 순회 도중 워커가 새 키를 끼워 넣어도 안전하다.
    QStringList runFlagKeys() const {
        QMutexLocker lock(&m_runningMutex);
        return m_runFlags.keys();
    }
    // platform 또는 platform#N 중 하나라도 돌고 있나.
    bool anyRunningFor(const QString &platform, const QString &except = QString()) const {
        const QString prefix = platform + "#";
        const QStringList keys = runFlagKeys();
        for (const QString &k : keys) {
            if (k == except) continue;
            if (k == platform || k.startsWith(prefix)) { if (platformRunning(k)) return true; }
        }
        return false;
    }
    void stopAllFor(const QString &platform) {
        const QString prefix = platform + "#";
        const QStringList keys = runFlagKeys();
        for (const QString &k : keys)
            if (k == platform || k.startsWith(prefix)) setPlatformRunning(k, false);
    }
    QString m_currentPlatform;

    // Terminal log window — 앱 안 창(TerminalWindow). 예전엔 Terminal.app 이었다.
    void openTerminalLog(const QString &platform, const QString &savePath = QString());
    // 백업 전용 창 — 중지 단추가 백업 워치독의 STOP 표식을 쓴다
    void openBackupTerminalLog();
    void writeTerminalLog(const QString &message, const QString &platform = QString());
    void closeTerminalLog(const QString &platform = QString());
    // ★ 앱 안 터미널 창 — 키(플랫폼·트랙)마다 하나. 메인 스레드에서만 만들고 만진다.
    QHash<QString, QPointer<TerminalWindow>> m_terminalWindows;
    // 메인 스레드 전용 — 없으면 만들고, 새 판을 시작하고(begin), 앞으로 띄운다.
    TerminalWindow *openTerminalWindow(const QString &key, const QString &savePath, bool interactive = false);
    void terminalWindowLive(const QString &key, const QString &line);       // \r 진행률 줄(어느 스레드든)
    void terminalWindowDone(const QString &key, const QString &label = QString(),
                            bool stopped = false);                          // 어느 스레드든
    void onTerminalStop(const QString &key);
    // 유튜브·니코동 배치 스크립트(bash) — 예전엔 Terminal.app 이 돌렸다. 이제 앱의 자식이다.
    QHash<QString, QPointer<QProcess>> m_batchProcs;
    void killBatchGroup(const QString &platform);
    // ハニワ 대화(REPL) — 앱 안 대화형 창에 붙은 파이썬
    QPointer<QProcess> m_haniwaProc;
    // 실제 Chrome 수집(m_realChrome — 한 번에 하나)이 쓰는 계정 출구. 미디어 다운로드는 메인 스레드
    //   콜백에서 돌아 계정 프록시가 안 보인다 — 이것을 그 HttpClient 에만 건다.
    QJsonObject m_realChromeProxyProfile;
    QJsonObject m_uiPalette;   // 마지막으로 받은 화면 테마 토큰(setUiPalette)
public:
    void closeAllTerminalLogs();
    void closeAllTerminalWindows();   // 본 창을 닫을 때 — 앱 안 터미널 창도 같이 닫는다
    QString m_terminalLogPath;
    QMap<QString, QString> m_terminalLogPaths;
    QMap<QString, qint64> m_lastStatsUpdate;

    // Log batching — 로그 배치 처리로 UI 부하 감소
    struct PendingLog { QString message; QString type; };
    QMap<QString, QList<PendingLog>> m_pendingLogs;
    QTimer *m_logFlushTimer = nullptr;
    void flushLogs();

    // 자동 유지보수 — 시작 시 정리, 종료 시 자식 프로세스 정리, 주기적 메모리 모니터
    void performStartupCleanup();
    void removeBackupConfs();        // rclone 임시 설정(되돌릴 수 있는 비밀번호) — 끌 때 · 켤 때
    void killChildProcesses();
    void memoryMonitorTick();
    QTimer *m_memoryMonitorTimer = nullptr;
    // 고침 꾸러미 확인 스레드 — 앱이 끝날 때 기다려 준다(종료 중에 네트워크를 붙든 채 남으면 죽는다)
    QPointer<QThread> m_hotfixThread;
    qint64 m_peakRssMB = 0;

    // 内閣会 내부 상태
    void naikakukaiTick();
    void naikakukaiPoll(const QJsonObject &watch);   // 감시 하나를 지금 돌린다(차례는 naikakukaiTick 이 고른다)
    QTimer *m_naikakukaiTimer = nullptr;
    QTimer *m_naikakukaiGapTimer = nullptr;   // 쉬는 시간만 남은 플랫폼이 풀리는 그 시각에 한 번(정밀 · 하나만)
    QJsonArray m_naikakukaiWatches;
    QJsonObject m_naikakukaiOptions;   // 内閣会가 받을 때 쓰는 옵션 {플랫폼: {키: 값}} — 감시 대상의 options 가 앞선다
    int m_naikakukaiIntervalMin = 30;
    // ★ 대상마다 마지막으로 본 시각(밀리초) · 플랫폼마다 마지막으로 띄운 시각 — 메인 스레드에서만 만진다
    QHash<QString, qint64> m_naikakukaiLastPoll;
    QHash<QString, qint64> m_naikakukaiPlatformLast;
    bool m_naikakukaiDiskGoneLogged = false;   // 디스크 빠짐/돌아옴을 한 줄씩만 적으려고
    QSet<QString> m_naikakukaiLowSpaceRoots;     // 거의 찬 저장 디스크(볼륨 뿌리) — 빠질 때와 돌아올 때 한 줄씩만
    bool m_autoResumeDone = false;          // autoResumeWatchers 는 앱이 뜬 뒤 한 번만
    void autoResumeWatchers();
    void loadHotfixFromDisk();                       // 켤 때 — 받아 둔 꾸러미를 곧장 쓴다(인터넷 없어도)
    void checkHotfix(bool manual);                   // 새 판이 있으면 받아 검사하고 쓴다
    QJsonObject hotfixState() const;
    void saveHotfixState(const QJsonObject &st) const;
    std::atomic<bool> m_naikakukaiRunning{false};
    // 内閣会가 띄운 수집의 플랫폼. 중지 버튼이 '그것만' 멈추게 하려고 둔다.
    //   사용자가 직접 시작한 수집까지 멈추면 안 되므로 구별이 필요하다.
    //   m_runningMutex 로 보호한다.
    QStringList m_naikakukaiActivePlatforms;   // 플랫폼이 다르면 함께 돈다

    // NAS 백업 워커 — 큐 + 진행률 + 2-thread 병렬
    // ★ 메모리 큐 X — 사용자 임시 디스크에 append-only 텍스트 큐 파일 사용.
    //   10만+ 파일 백업해도 메모리 안 먹음 (한 줄씩 stream 처리).
    //   cursor file (offset) 로 진행 위치 추적 → 워커 재시작해도 이어서.
    QString m_backupQueuePath;    // <tempBase>/abiwa_backup_queue.txt (append-only)
    QString m_backupOffsetPath;   // <tempBase>/abiwa_backup_queue.offset (8 bytes qint64)
    qint64  m_backupQueueOffset = 0;  // 다음에 읽을 byte offset (메모리 cache, 항상 file 과 동기)
    QMutex  m_backupQueueMutex;       // 큐 파일 + offset + counts 동시 보호
    QList<QThread*> m_backupThreads;
    std::atomic<bool> m_backupRunning{false};   // 워커가 살아 있나(대기열이 비어도 1초마다 돈다) — '바쁨' 이 아니다
    std::atomic<int>  m_backupBusy{0};          // 대기열을 비우는 중인 워커 수 — 첫 항목을 집을 때 올리고, 비면 내린다
    // 진행률 추적 (file 큐와 별도로 atomic — UI emit 시 매번 file 스캔 안 함)
    std::atomic<qint64> m_backupTotalBytes{0};
    std::atomic<qint64> m_backupDoneBytes{0};
    std::atomic<int> m_backupTotalCount{0};
    std::atomic<int> m_backupDoneCount{0};
    std::atomic<qint64> m_backupLastProgressMs{0};
    // ★ 터미널 진행률 표시 — backupNow / resync 시 외부 Terminal.app 열어서 자세히 표시
    //   ★ '도는 중' 이 아니라 '멈춰라' 깃발이기도 하다 — 중지하면 스레드가 마무리하는 동안에도 false 다.
    std::atomic<bool> m_backupTerminalActive{false};
    std::atomic<int>  m_manualBackupBusy{0};   // 살아 있는 손 백업 스레드 수(지금 백업 · rclone · 원격) — 잠 막기용
    std::atomic<qint64> m_backupStartMs{0};    // 시작 시각 (속도/ETA 계산)
    std::atomic<qint64> m_backupSkipCount{0};  // skip 카운트 (이미 백업된 파일)
    std::atomic<qint64> m_backupFailCount{0};  // 실패 카운트
    QMutex m_backupTerminalMutex;              // 터미널 write 동시성 보호
    // 디스크 큐 helpers
    void initBackupQueuePaths();           // tempBase 변경되거나 첫 호출 시 path 설정
    void enqueueBackupItem(const QString &localPath, qint64 size);  // append + size atomic 증가
    bool dequeueBackupItem(QString &outPath);  // 다음 줄 읽기 → offset advance + 저장
    void resetBackupQueueIfDrained();      // EOF + 새 enqueue 없으면 truncate + offset=0
    void backupWorker();
    void recalcBackupTotals();  // 큐 전체 용량 사전 분석 (file 한 번 스캔)
    void emitBackupProgress();  // UI 에 진행률 전송

    // ★ NAS watchdog — 30초마다 마운트 상태 체크, 끊기면 자동 재마운트
    QTimer *m_nasWatchdogTimer = nullptr;
    bool m_nasReconnectInProgress = false;
    void nasWatchdogTick();
    void silentRemountWebDav();  // prompt 없는 재마운트 시도
    // ★ NAS 연결 유지(keep-alive) — 공유기 NAT/서버가 유휴 TCP 세션을 끊어
    //   "마운트는 보이는데 접근하면 Broken pipe" 가 되는 것을 막는다.
    QStringList networkMountPoints() const;   // 현재 마운트된 네트워크 볼륨(마운틴 덕 포함)
    bool probeMountAlive(const QString &mountPoint, int timeoutMs);  // 별도 프로세스로 안전 확인
    bool m_nasProbeInProgress = false;
    QMap<QString, int> m_nasDeadStreak;       // 마운트별 연속 실패 횟수

    // ★ 무결성 검사 워커 — config["integrityCheck"]=true 일 때 enqueue.
    void enqueueIntegrityCheck(const QString &localPath, const QString &platform);
    void setIntegrityActiveForPlatform(const QString &platform, bool enabled);  // collector 시작 시 호출
    struct IntegrityItem { QString path; QString platform; };
    QList<IntegrityItem> m_integrityQueue;
    QMutex m_integrityQueueMutex;
    QSet<QString> m_integrityActivePlatforms;  // 토글 ON 한 플랫폼
    QThread *m_integrityThread = nullptr;
    std::atomic<bool> m_integrityRunning{false};
    void integrityWorker();

    // 이메일 IMAP 감시 상태 (内閣会 알림 트리거)
    QTimer *m_emailWatchTimer = nullptr;
    QString m_emailServer;
    int m_emailPort = 993;
    QString m_emailUser;
    QString m_emailPass;
    QString m_emailFilterFrom;
    QString m_emailFilterSubject;
    int m_emailLastUid = 0;
    void emailWatchTick();

    // Per-platform threads — 동시 병렬 수집
    QMap<QString, QThread*> m_collectionThreads;

    // Collection runners (all inline in main app)
    void runTwitterCollection(const QJsonObject &config);
    void runTwitterSpace(const QJsonObject &config);   // 트위터 스페이스(오디오) — yt-dlp 다운로드
    void runBlueskyCollection(const QJsonObject &config);
    void runDiscordCollection(const QJsonObject &config);
    void runInstagramCollection(const QJsonObject &config);
    void runYoutubeDownload(const QJsonObject &config);
    // ★ 같은 플랫폼(youtube · niconico)의 yt-dlp 판은 하나만 — 두 판이 같은 상태 파일(abiwa_<플랫폼>/miyo_yt_status.txt)을
    //   써서 먼저 끝난 쪽의 DONE 이 다른 판의 뒤처리('_complete 만 남기기' 의 정리까지)를 그 판의 yt-dlp 가 아직 쓰는 중에 돌렸다.
    //   깃발(platformRunning)이 아니라 일꾼이 살아 있는지로 본다 — 중지한 판도 뒤처리가 끝날 때까지 산다.
    bool ytWorkerBegin(const QString &platform);
    void ytWorkerEnd(const QString &platform);
    bool ytWorkerBusy(const QString &platform) const;
    //   중지한 판의 bash · yt-dlp 가 아직 살아 있는가(메인 스레드에서만) — 일꾼은 DONE 을 보면 바로 끝나지만 스크립트는 1초마다 중지
    //   표식을 보고 그 뒤에 yt-dlp 를 끝낸다. 그 사이 새 판이 표식을 지우면 옛 yt-dlp 가 멈추지 않고 같은 상태 파일을 썼다(검토).
    bool ytBatchAlive(const QString &platform) const;
    void ytRefuseStart(const QString &platform, const QString &why);   // 막은 시작 — 기록하고, 필요하면 탭을 되돌린다
    //   판을 시작하며 장부에 더한 줄 수(内閣会가 '새 영상' 을 셀 때 뺀다)
    void ytNoteArchivePrimed(const QString &platform, int lines);
    int ytTakeArchivePrimed(const QString &platform);
    mutable QMutex m_ytWorkerMutex;
    QSet<QString> m_ytWorkerActive;
    QHash<QString, int> m_ytArchivePrimed;
    void runPixivCollection(const QJsonObject &config);
    void runWebCrawlCollection(const QJsonObject &config);  // 웹 크롤 모드 (API 대체)

    // 経済産業省 연계: 실제 페이지 캡쳐 — 워커 스레드에서 호출, 메인 스레드 QWebEngine으로
    //   tweetUrl을 로드하고 렌더된 outerHTML을 saveDir/filename.html에 저장.
    //   첫 호출 시 cookies 인자의 쿠키를 cookieStore에 주입 (logged-in 상태 보장).
    //   동시에 여러 워커가 호출하면 m_realCaptureMutex로 직렬화.
    //   returns true on success (file saved).
    bool captureRealTweetPage(const QString &tweetUrl,
                              const QString &saveDir,
                              const QString &filename,
                              const QList<QNetworkCookie> &cookies = {},
                              int waitMs = 5000);

    // CDP (실제 Chrome) 기반 캡쳐 — QWebEngine으로는 x.com 등이 anti-bot shell 반환.
    //   실제 Chrome으로 navigate → outerHTML → 저장. 같은 m_captureChrome 인스턴스를
    //   이어서 재사용 (한 번 띄우면 batch 내내 살려둠 → 페이지마다 새로 띄우는 비용 회피).
    // ★ r56 — 캡쳐가 '어떻게' 끝났나. bool 은 '제 자리에 진짜 캡쳐가 있다' 만 참이다.
    //   Staged: 진짜 캡쳐는 받았지만 저장 폴더로 아직 못 옮겨 임시 디스크(.abiwa_cap)에 두었다(옆에 <파일>.dest.json).
    //           앱 시작 · 트위터/크롤 수집 시작 때 다시 옮긴다 — 그 자리에 카드를 '덮어쓰지' 말 것.
    //   NeedsLogin: loginCheckJs 가 참(로그인 화면) — 캡쳐하지 않았다. LoginAware 가 로그인 대기 뒤 한 번 더 한다.
    enum class CaptureResult { Failed = 0, Saved, Staged, NeedsLogin };
    bool captureRealPageCDP(const QString &url,
                            const QString &saveDir,
                            const QString &filename,
                            int waitMs = 6000,
                            const QList<QNetworkCookie> &cookies = {},
                            CaptureResult *result = nullptr,
                            const QString &loginCheckJs = QString());
    // ★ 임시 디스크에 남은 진짜 캡쳐를 제 자리로 옮긴다(옆 기록 .dest.json 을 따라). 기록이 없는 옛 것(r55 까지)은
    //   twitterRoot(<트위터 저장 경로>/twitter) 안 */captures 에서 같은 이름의 카드를 찾아 바꾼다 — 그 밖은 찾지 않는다.
    //   옮긴 수를 돌려준다. 워커 스레드에서 부른다(NAS 복사로 오래 걸릴 수 있다).
    int deliverStagedCaptures(const QString &twitterRoot = QString());
    // 이 자리로 옮겨지기를 기다리는 진짜 캡쳐가 임시 디스크에 있나 — 있으면 다시 캡쳐하지 않는다(같은 글을 두 번 받지 않게)
    bool stagedCapturePending(const QString &filePath) const;
    // ★ r56 검토 — 임시 디스크 → 제 자리 옮기기의 잠금. 옮기기(앱 시작 · 수집 시작 · 캡쳐의 다시 옮기기)와, 그 자리에 대신 카드를
    //   쓰는 트위터(captureTweet)가 함께 잡는다 — 카드가 막 옮겨진 진짜 캡쳐를 덮지 않게.
    QRecursiveMutex &stagedDeliveryMutex() { return m_stagedDeliverMutex; }

    // ★ 로그인 대기 가능 캡쳐 — 첫 navigate 후 로그인 페이지 감지하면 사용자가
    //   Chrome 창에서 직접 로그인 후 GUI '확인' 버튼 누를 때까지 대기.
    //   loginCheckJs: 로그인 안 됐을 때 true 반환하는 JS 표현식
    //   platform: 로그인 대기 알림 그룹 (instagram, pixiv, ...)
    //   config: 있으면 cookiesForCapture(platform, config)가 자동으로 계정 쿠키 주입
    //           → 캡쳐 시작 시 모든 플랫폼이 항상 "로그인된 상태"로 시작
    // 그 진짜 캡처가 이미 끝나 있나(합성 카드가 아닌 진짜 페이지) — 이번에 새로 받은 것과 가르려고(일찍 멈춤의 캡처 실패 셈)
    bool realCaptureFinished(const QString &saveDir, const QString &filename) const;
    bool captureRealPageCDPLoginAware(const QString &url,
                                      const QString &saveDir,
                                      const QString &filename,
                                      const QString &loginCheckJs,
                                      const QString &platform,
                                      int waitMs = 8000,
                                      const QList<QNetworkCookie> &cookies = {},
                                      const QJsonObject &config = {},
                                      CaptureResult *result = nullptr);

    // ★ 플랫폼별 계정 쿠키 빌드 — 캡쳐 chrome 으로 로그인 상태 보장.
    //   config["accounts"][0] 우선 → fallback config 최상단 키 (sessionId/cookie/auth_token 등)
    //   추가로 config["captureCookie"] (사용자 입력 raw cookie) 까지 합쳐 반환.
    QList<QNetworkCookie> cookiesForCapture(const QString &platform, const QJsonObject &config) const;

    // 첫 호출 시 Network.setCookie로 쿠키 주입 (login 세션). 호출 시점에 세팅하고 이후 재사용.
    //   chromePtr: 어떤 Chrome 인스턴스에 주입할지 (null이면 현재 thread의 chromePtr).
    void injectCdpCookies(const QList<QNetworkCookie> &cookies);

    // 새 플랫폼 (Tumblr, SpinSpin, Asked, 経済産業省/크롤링)
    void runTumblrCollection(const QJsonObject &config);
    void runSpinSpinCollection(const QJsonObject &config);
    void runAskedCollection(const QJsonObject &config);
    void runCrawlCollection(const QJsonObject &config);
    // ★ 끝까지 기록 — 앱형 사이트(트위터 · 미스키 …)를 끝까지 내리며 페이지가 받은 글 자료(JSON)와 첨부 원본을
    //   outDir 에 남긴다(tools/crawl_record.py, 헤드리스 Chrome for Testing). 워커 스레드에서 부른다.
    //   alive() 가 거짓이 되면(중지 · 새 판) 도우미를 내린다. 글이나 첨부를 하나라도 남겼으면 true.
    bool runCrawlRecord(const QString &url, const QString &outDir, const QList<QNetworkCookie> &cookies,
                        bool headful, const QString &loginCheckJs, const std::function<bool()> &alive);
    // 주소의 호스트로 저장된 계정 로그인을 고른다(x.com → 트위터 계정 …). 없으면 빈 목록. label 엔 계정 이름만.
    QList<QNetworkCookie> savedLoginCookiesForHost(const QString &host, QString *label = nullptr) const;
    // ★ Pixiv Fanbox (멤버십 컨텐츠 다운)
    void runFanboxCollection(const QJsonObject &config);
    Q_INVOKABLE void refreshFanboxSession();  // FANBOXSESSID 자동 추출
    SiteCrawler *m_crawler = nullptr;

    // 실제 Chrome 브라우저(CDP) 모드 — config["method"] == "chrome" 일 때 사용
    void runRealChromeCollection(const QJsonObject &config);
    RealChromeCrawler *m_realChrome = nullptr;
    // captureRealPageCDP — 단일 모드용 (sequential 캡쳐)
    RealChromeCrawler *m_captureChrome = nullptr;
    QMutex m_captureChromeMutex;       // 단일 Chrome 사용 시 직렬화
    bool m_captureChromeStarted = false;
    // ★ 병렬 모드: 각 trackKey마다 자기 Chrome 인스턴스 — 다른 디버그 포트로 격리
    QMap<QString, RealChromeCrawler*> m_captureChromesPerThread;
    QMutex m_capChromeMapMutex;
    // ★ r56 — 지난 캡쳐가 로그인된 채 끝난 Chrome(열쇠 + 플랫폼). 여기 있으면 LoginAware 가 사전 navigate(같은 페이지를
    //   한 번 더 여는 것)를 건너뛰고 캡쳐 안에서 로그인을 본다. 실패 · 로그인 화면이면 빼서 다음엔 원래 길로.
    QSet<QString> m_capLoginOkKeys;
    QMutex m_capLoginOkMutex;
    // ★ r56 — 옮겨지기를 기다리는 진짜 캡쳐: 저장할 자리(정리된 절대 경로) → 임시 디스크의 파일
    QHash<QString, QString> m_stagedCaptures;
    mutable QMutex m_stagedCapturesMutex;
    // 임시 디스크의 캡쳐 하나를 제 자리로(튼튼한 복사 · 크기 확인 · 메타 · 백업 큐). 되면 임시 파일과 옆 기록을 지운다.
    bool deliverStagedFile(const QString &staged, const QString &dest, const QString &url, QString *why);
    void noteStagedCapture(const QString &dest, const QString &staged);   // staged 가 비면 지운다
    // ★ r56 검토 — 이 자리의 진짜 캡쳐가 임시 디스크에 있으면 지금 옮겨 본다(트위터 밖 플랫폼의 캡쳐가 다음 판에 옮겨지게). 되면 true
    bool retryStagedCapture(const QString &dest);
    QRecursiveMutex m_stagedDeliverMutex;
    // 디스크가 붙어 있는데도 옮기기에 실패한 임시 파일 → (그때 시각 ms, 까닭). 한동안 다시 하지 않는다(m_stagedCapturesMutex 로 지킨다)
    QHash<QString, QPair<qint64, QString>> m_deliverBackoff;
    int m_nextCapPort = 0;   // 0 이면 처음 배정할 때 Common::capturePortBase() + 1 로 시작
    // 수집 중 실패 건수. 디스코드 'all' 모드의 하위 수집과, 라우팅에 없는
    // 플랫폼이 들어온 경우를 센다. 0 이 아니면 '완료' 라고 말하지 않는다.
    int m_collectionErrorCount = 0;
    // ★ trackKey → 디버그 포트 고정. 예전엔 맵에 트랙을 처음 넣을 때만 포트를 배정해서,
    //   Chrome 이 죽어 재생성될 때 기본값 9223 으로 되돌아갔다. start() 는 그 포트를 쓰는
    //   프로세스를 죽이므로 다른 트랙의 멀쩡한 Chrome 을 잡아버린다.
    QMap<QString, int> m_capPortPerThread;
    int capturePortFor(const QString &trackKey);
    // ★ 캡쳐 카운터 — N 회마다 Chrome 재시작 (메모리 누수 방지, 60+개 다운 안정성)
    QMap<QString, int> m_captureCountsPerKey;
    // RAM 제한 — 동시 실행 Chromium 1개로 제한 (메모리 우선)
    // ★ 8GB Mac OOM 방지 + 디스크 마운트 해제 방지 — 캡쳐 quality 그대로, 속도만 느려짐
    QSemaphore m_chromeCapacitySem{1};
    std::atomic<bool> m_organizeRunning{false};   // 정리하기는 한 번에 하나
    std::atomic<bool> m_organizeStop{false};
    QPointer<QThread> m_organizeThread;            // 끌 때 기다린다(aboutToQuit)
    std::atomic<bool> m_followListRunning{false};
    std::atomic<bool> m_followListRun{false};
    std::atomic<qint64> m_followListPid{0};       // 가져오기가 띄운 트위터 도우미 — 그만 · 끄기가 바로 끊는다
    QPointer<QThread> m_followListThread;
    QList<QPointer<QThread>> m_manualBackupThreads;   // 지금 백업 · rclone · 원격 — 끌 때 멈추고 기다린다

    // ★ 동시 수집 작업 자체 제한 — 여러 플랫폼 동시 돌릴 때 메모리 중첩 방지
    //   2개 동시 OK. 3번째는 큐에서 대기. 끝나면 자동으로 다음 시작.
    QSemaphore m_collectionCapacitySem{2};  // 옛 통합 sem (호환용)
    // ★ Platform 별 동시성 제한 — 각 기능 특성에 맞춤
    //   YouTube: yt-dlp/ffmpeg 무거움 → 1
    //   Instagram: rate limit / login pause → 1
    //   Pixiv/Fanbox: 이미지 + API → 2
    //   Twitter/Bluesky: API rate limit → 2
    //   Tumblr/Discord/SpinSpin/Asked/Crawl: 비교적 가벼움 → 3
    QMap<QString, QSemaphore*> m_platformSems;
    QMap<QString, int> m_platformSemCap;   // 현재 논리적 capacity (설정 변경 시 라이브 조정용)
    QMutex m_platformSemsMutex;
    QSemaphore* platformSem(const QString &platform);  // 동적 생성 / 조회 (설정 maxConcurrent 반영)

    // ★ 로그인 대기 — platform별로 분리 (Instagram/Pixiv 동시 대기 가능)
    QMap<QString, QSemaphore*> m_loginPauseSems;
    QMutex m_loginPauseMutex;

    // 새트윗/새글 확인용
    QMap<QString, QJsonObject> m_lastConfig;     // platform → last collection config
    class TwitterCollector *m_twitterCollector = nullptr;
    BlueskyCollector *m_blueskyCollector = nullptr;

    // WebDAV 업로더 (NAS — Synology 등)
    WebDavUploader *m_webdav = nullptr;
};
