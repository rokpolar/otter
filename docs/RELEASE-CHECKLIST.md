# GitHub 릴리스 체크리스트

Otter는 **GitHub Releases로 배포합니다.** Google Play 등 앱 스토어에는 올리지 않습니다(2026-12-04 결정).
사용자는 릴리스 페이지에서 플랫폼별 파일을 내려받아 설치합니다. Windows는 게시 후 winget으로 같은 ZIP을 설치할 수 있습니다.
표기: ✅ 저장소에서 확인 · ⚠️ 조치 필요 · ❓ 확인 필요(코드만으로 판단 불가)

## 릴리스 절차

1. `main`의 CI가 모두 통과했는지 확인합니다.
2. 앱 표시 버전과 같은 버전 태그를 올립니다. 첫 공개 릴리스는 `v1.1.0`, 현재 버전은 `v1.1.1`입니다(Android `versionName`·Mac `CFBundleShortVersionString` 1.1.1).
   `release` 워크플로가 macOS DMG, Windows x64 ZIP, Android APK, `SHA256SUMS.txt`, `Otter-<버전>-winget-manifests.zip`을 모아 릴리스 **초안**을 만들고, 설치 파일에 GitHub 아티팩트 증명을 붙입니다.
   Ubuntu 호스트는 실기 검증을 마친 뒤 릴리스에 추가합니다.
3. 초안의 체크 항목을 확인합니다.
   - Android APK의 서명을 `apksigner verify --print-certs`로 확인합니다.
   - 깨끗한 환경에 각 파일을 설치해 봅니다.
4. 노트의 "Checked on"에 실제 확인한 기기·OS·연결 방식을 적습니다.
5. 확인이 끝나면 노트 맨 위의 확인 목록을 지우고 초안을 게시합니다. 노트의 설치 안내(APK 인증서 지문, Mac "그래도 열기", Windows SmartScreen·Smart App Control 조건, 체크섬·`gh attestation verify`, AOA 연결 조건)는 남깁니다.
   초안을 게시하면 winget 작업이 돌아갑니다. `WINGET_TOKEN`이 없거나 `rokpolar.Otter`가 아직 winget-pkgs에 없으면 그 작업은 풀 리퀘스트를 만들지 않고 넘어갑니다.

## WinGet

winget은 GitHub Releases의 Windows ZIP을 설치할 뿐이며, 앱 스토어 등록이 아닙니다.
식별자는 `rokpolar.Otter`입니다. ZIP 안의 `Otter.exe`는 옆의 DLL과 `SidecarRuntime`에 의존하므로 매니페스트는 `NestedInstallerType: portable`과 `ArchiveBinariesDependOnPath: true`를 유지합니다.

1. 태그를 올려 초안을 만든 뒤, 초안의 `Otter-<버전>-winget-manifests.zip`을 풉니다. 안의 경로는 `manifests/r/rokpolar/Otter/<버전>/`입니다.
2. 그 폴더로 [microsoft/winget-pkgs](https://github.com/microsoft/winget-pkgs)에 첫 풀 리퀘스트를 직접 엽니다. 이 저장소의 워크플로는 그 풀 리퀘스트를 대신 열지 않습니다.
3. 첫 버전이 머지된 뒤, 저장소 시크릿 `WINGET_TOKEN`에 classic PAT(`public_repo` 범위)를 넣습니다. 토큰 소유자 계정이 `rokpolar/winget-pkgs` 포크에 푸시할 수 있어야 합니다. 시크릿이 없으면 winget 단계는 건너뜁니다.
4. 다음 릴리스부터는 초안을 게시할 때 `vedantmgoyal9/winget-releaser`가 후속 풀 리퀘스트를 엽니다. 자동 풀 리퀘스트가 `ArchiveBinariesDependOnPath`나 portable 설정을 빼면 머지 전에 첫 매니페스트와 같게 되돌립니다.

## 나중에 무료 코드 서명 (SignPath Foundation)

지금은 서명하지 않습니다(2026-12-06, #63). SmartScreen 경고를 줄이려면 [SignPath Foundation](https://signpath.org/)의 오픈소스 무료 서명을 신청할 수 있습니다. 조건은 [SignPath Foundation 조건](https://signpath.org/terms.html)에 있습니다. 이 저장소는 MIT이고 릴리스 빌드는 GitHub 호스트 러너에서 돌아 신청 요건과 맞습니다. 승인 전에는 서명 단계를 넣지 않습니다.

승인 뒤에는 `.github/workflows/windows.yml`의 `dotnet publish`와 `actions/upload-artifact` 사이에 넣습니다. 서명 전 폴더를 아티팩트로 올린 다음 `signpath/github-action-submit-signing-request`가 서명한 파일을 돌려받고, 그 폴더를 `Otter-win-x64` 아티팩트로 올립니다. `release.yml`은 그 아티팩트를 ZIP으로 묶은 뒤 해시와 증명을 만듭니다. 비밀 `SIGNPATH_API_TOKEN`이 필요합니다.

## Android APK

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| applicationId | ✅ | `com.rokpolar.otter`. 이전 `com.rokpolar.myapp` 설치본과는 별개 앱입니다 |
| versionCode / versionName | ✅ | 3 / 1.1.1. 설치본 위에 업데이트하려면 릴리스마다 versionCode를 올려야 합니다 |
| 릴리스 키 서명 | ✅ | 키는 `android/secrets.properties`(git 제외)나 `OTTER_RELEASE_*` 환경변수로 줍니다. 없으면 미서명 APK가 나옵니다. `-PrequireReleaseSigning=true`이면 키가 없을 때 빌드가 실패합니다 |
| CI 서명 APK | ✅ | 저장소 Secrets 4개를 등록했습니다(2026-12-04). `signed` 수동 실행에서 `apksigner`가 릴리스 키 서명을 확인했습니다(인증서 `CN=Otter, O=rokpolar`, SHA-256 `a83dfcb7…fd592c7`). 태그 릴리스는 항상 서명합니다 |
| 키 보관 | ⚠️ | 스토어 없이 배포하므로 이 키가 앱의 **영구 서명 키**입니다. 키를 잃거나 바꾸면 사용자는 앱을 지우고 다시 설치해야 합니다. 키스토어와 비밀번호는 저장소 밖 두 곳 이상에 백업합니다. 서명 인증서 SHA-256: `a8:3d:fc:b7:a6:6d:53:51:cd:0d:65:c7:ed:42:1a:88:8c:e9:72:3f:1d:80:4b:f9:d5:95:c3:46:4f:d5:92:c7`. 설치 파일을 받은 사용자는 이 값과 비교할 수 있습니다 |
| 디버그 빌드와 공존 | ❓ | `installDebug`로 설치한 기기에는 릴리스 APK를 덮어 설치할 수 없습니다(서명 불일치). 개발 기기는 앱을 지운 뒤 설치합니다 |
| 설치 안내 | ✅ | 사용자는 브라우저나 파일 앱에 "출처를 알 수 없는 앱 설치" 권한을 줘야 합니다. Samsung은 자동 차단도 꺼야 합니다. README 첫 화면에 적었고, 앱 홈 화면은 Samsung 기기에만 자동 차단 안내를 보여 줍니다 |
| targetSdk / compileSdk | ✅ | 36 / 36, minSdk 29 |
| 코드 축소(R8) | ✅ | 꺼져 있습니다. 의존성이 적어 필수는 아닙니다 |
| Lint | ✅ | 오류 0, 경고 0. 의도적으로 끈 항목은 `android/app/lint.xml`에 사유와 함께 기록했습니다 |

`android/secrets.properties` 형식:

```properties
storeFile=/절대/경로/release.jks
storePassword=...
keyAlias=release
keyPassword=...
```

CI 서명에 필요한 저장소 Secrets:

| 이름 | 값 |
| --- | --- |
| `OTTER_RELEASE_STORE_BASE64` | 키스토어 파일의 base64(`base64 -i release.jks`) |
| `OTTER_RELEASE_STORE_PASSWORD` | 키스토어 비밀번호 |
| `OTTER_RELEASE_KEY_ALIAS` | 키 별칭 |
| `OTTER_RELEASE_KEY_PASSWORD` | 키 비밀번호 |

## 권한·컴포넌트

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| 권한 | ✅ | `INTERNET`만 씁니다. 용도는 ADB 포워딩을 위한 `127.0.0.1` 루프백 소켓이고, 외부 서버에 접속하는 코드는 없습니다 |
| 내보낸 컴포넌트 | ✅ | `MainActivity`(런처·USB 액세서리 인텐트)만 exported. `SettingsActivity`는 비공개 |
| 소켓 노출 | ✅ | `127.0.0.1`에만 바인드하고 루프백이 아닌 연결은 거부합니다 |
| USB 사용자 동의 | ✅ | AOA는 Android 시스템 액세서리 대화상자, ADB는 USB 디버깅 승인 대화상자를 씁니다 |
| AOA 식별 문자열 | ✅ | 설명 `Otter USB Display`, URI 없음 |
| 백업 | ✅ | `allowBackup=false`(API 29–30)와 모든 항목을 제외한 `dataExtractionRules`(API 31+). 설정은 기기 밖으로 나가지 않습니다 |
| 자격 증명 저장 | ✅ | 저장하는 자격 증명이 없습니다 |

## 공개 저장소 정보

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| 개인정보 안내 | ✅ | [PRIVACY.md](PRIVACY.md). 수집·전송하는 개인 데이터가 없습니다(분석·광고·충돌 보고 SDK 없음). 스토어용 별도 URL은 필요 없습니다 |
| 라이선스 | ✅ | 저장소는 [MIT](../LICENSE)(2026-12-04 결정). Android 앱은 설정 › 오픈소스 라이선스에서 AndroidX·Material 등 Apache-2.0 고지를 보여 줍니다 |
| 호스트 필요 안내 | ⚠️ | 데스크톱 호스트가 없으면 앱은 대기 화면만 보여 줍니다. 릴리스 노트와 README 첫 화면에 "컴퓨터용 Otter와 함께 쓰는 앱"임을 적습니다 |

## 태블릿·대화면

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| 방향·세로 모드 | ✅ | 대기 중에는 자유 회전하고, 연결하면 그때 방향으로 고정합니다(`SCREEN_ORIENTATION_LOCKED`). Mac(TB710FU, Galaxy A17)과 Windows(TB710FU)에서 실기 확인 |
| 다중 창·크기 변경 | ✅ | `configChanges`를 보강했습니다. Galaxy A17 자유 창, TB710FU 분할 화면 실기 확인 |
| 스타일러스 | ✅ | 필압·기울기·호버·지우개 전송, 로컬 잉크 미리보기 |
| 키보드·마우스 | ❓ | 태블릿에 연결한 외부 입력 장치 동작은 미확인 |

## 안정성·진단

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| 충돌 보고 | ❓ | 외부 충돌 보고 SDK가 없습니다(로컬 우선 원칙). 스토어 통계도 없으므로 GitHub Issue와 진단 내보내기에 의존합니다 |
| 진단 | ✅ | Android 설정 화면에서 최근 연결 기록(200줄)을 공유 시트로 내보내고, 데스크톱 호스트는 진단을 복사합니다. 외부로 자동 전송하지 않습니다 |

## 데스크톱 호스트

| 플랫폼 | 상태 | 내용 |
| --- | --- | --- |
| macOS | ✅ | CI DMG(임시 서명, 공증 없음)를 그대로 올립니다(2026-12-04 결정). Apple Silicon 전용(arm64), macOS 14 이상. 사용자는 처음 한 번 개인정보 보호 및 보안 › 그래도 열기로 엽니다(README, 릴리스 노트). 임시 서명이라 업데이트 후 화면 기록·손쉬운 사용 권한을 다시 허용해야 할 수 있습니다. 비공개 CGVirtualDisplay API를 써서 Mac App Store에는 낼 수 없습니다 |
| Windows | ✅ | CI x64 ZIP(자체 포함 .NET, `SidecarRuntime`)을 코드 서명 없이 올립니다(2026-12-06 결정, #63). SmartScreen 경고는 **추가 정보 → 실행**으로 넘깁니다(README, 릴리스 노트). Smart App Control이 켜진 Windows 11은 지원하지 않습니다. 해시는 `SHA256SUMS.txt`, 빌드 출처는 `gh attestation verify`로 확인합니다. winget 식별자는 `rokpolar.Otter`이며 첫 제출은 수동입니다. Python·FFmpeg·adb는 따로 설치해야 합니다. WPF 앱과 실제 USB 태블릿을 함께 쓴 실기는 아직 없습니다(#84) |
| Ubuntu | ⚠️ | 첫 릴리스에 넣지 않습니다. `.deb`는 CI에서 만들지만 실기 검증 전입니다 |
