# GitHub 릴리스 체크리스트

Otter는 **GitHub Releases로만 배포합니다.** Google Play 등 앱 스토어에는 올리지 않습니다(2026-12-04 결정).
사용자는 릴리스 페이지에서 플랫폼별 파일을 내려받아 설치합니다.
표기: ✅ 저장소에서 확인 · ⚠️ 조치 필요 · ❓ 확인 필요(코드만으로 판단 불가)

## 릴리스 절차

배포 전 실기는 설치·연결(미러링·확장)·화면·입력·케이블 재연결만, 기기 1대로 1번씩 합니다(2026-12-08 결정). 반복·장시간 시험과 원인 조사는 배포를 막지 않으며, 사용자 보고가 오면 다룹니다.

1. `main`의 CI가 모두 통과했는지 확인합니다.
2. 앱 표시 버전과 같은 버전 태그를 올립니다. 첫 공개 릴리스는 `v1.1.0`, Windows·Ubuntu 첫 통합 배포는 `v1.2.0`, 현재 빌드 버전은 `v1.3.1`입니다(Android `versionName`·Mac `CFBundleShortVersionString`·Windows `Directory.Build.props`의 `Version` 1.3.1).
   `release` 워크플로가 macOS DMG, Windows x64 설치 파일(setup EXE), Ubuntu `.deb`, Android APK와 `SHA256SUMS.txt`를 모아 릴리스 **초안**을 만듭니다.
   Ubuntu `.deb` 버전은 앱 태그와 별도로 관리하며 현재 빌드 버전은 `1.1.1`입니다.
3. 초안의 체크 항목을 확인합니다.
   - Android APK의 서명을 `apksigner verify --print-certs`로 확인합니다.
   - 초안에서 Ubuntu `.deb`를 내려받아 `SHA256SUMS.txt`의 해시와 대조합니다.
4. 노트의 "Checked on"에 실제 확인한 기기·OS·연결 방식만 적습니다. 확인하지 않은 항목은 "확인하지 않음"에, 알려진 문제는 따로 적습니다.
5. 확인이 끝나면 노트 맨 위의 확인 목록을 지우고 초안을 게시합니다. 노트의 설치 안내(APK 인증서 지문, Mac "그래도 열기", Windows SmartScreen·Smart App Control 조건, AOA 연결 조건)는 남깁니다.

## Android APK

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| applicationId | ✅ | `com.rokpolar.otter`. 이전 `com.rokpolar.myapp` 설치본과는 별개 앱입니다 |
| versionCode / versionName | ✅ | 6 / 1.3.1. 설치본 위에 업데이트하려면 릴리스마다 versionCode를 올려야 합니다 |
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

## macOS 서명 인증서

macOS는 화면 기록과 손쉬운 사용 권한을 앱의 코드 서명에 묶어 기억합니다. 임시 서명은 빌드마다 달라져 업데이트하면 권한이 풀립니다. 그래서 릴리스 DMG의 앱은 언제나 같은 자체 서명 인증서로 서명합니다. 공증은 하지 않으므로 처음 한 번 "그래도 열기"는 그대로 필요합니다.

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| 인증서 등록 | ✅ | 저장소 Secrets 2개를 등록했습니다(2026-12-22, 인증서 `CN=Otter Release, O=rokpolar`, SHA-1 `15:c1:35:d5:95:cf:49:7e:f9:b1:7d:0e:a7:40:05:ee:74:3e:1e:b4`). 등록하기 전에는 태그 릴리스가 실패합니다 |
| CI 서명 | ✅ | 태그 릴리스는 항상 서명합니다. 2026-12-22 `apple` 수동 실행에서 릴리스 인증서 서명과 지정 요구 사항(`certificate root = H"15c135d5...743e1eb4"`)을 확인했습니다. PR과 포크는 임시 서명으로 빌드합니다(`apple/scripts/ci-signing.sh`) |
| 서명 확인 | ✅ | CI가 앱의 지정 요구 사항(designated requirement)이 `identifier "com.rokpolar.otter" and certificate root = H"<인증서 SHA-1>"`(또는 `certificate leaf`)인지 검사하고, cdhash이면 실패합니다 |
| 인증서 보관 | ⚠️ | Android 키처럼 **영구 서명 키**입니다. 잃거나 바꾸면 모든 사용자가 권한을 다시 허용해야 합니다. GitHub Secrets에서는 값을 다시 꺼낼 수 없으므로 `.p12` 파일과 비밀번호를 저장소 밖 두 곳 이상에 백업합니다. 인증서를 갱신해도 새 인증서가 되므로 유효 기간을 10000일로 만듭니다 |
| 로컬 네트워크 권한 | ❓ | 이 권한도 코드 서명으로 앱을 구분하지만, Apple은 자체 발급 인증서만 확실하다고 안내합니다([TN3179](https://developer.apple.com/documentation/technotes/tn3179-understanding-local-network-privacy)). 자체 서명 인증서로 유지되는지는 서명한 두 버전을 차례로 설치해 확인해야 합니다 |

인증서 만들기(Mac에서 **한 번만**, 저장소 밖 폴더에서). 비밀번호는 비밀번호 관리자에서 길고 무작위로 만들고, 둘째 명령이 물을 때 입력합니다. macOS가 읽을 수 있는 형식으로 만들도록 `/usr/bin/openssl`을 씁니다.

```bash
mkdir -m 700 ~/otter-signing && cd ~/otter-signing
/usr/bin/openssl req -new -x509 -newkey rsa:3072 -nodes -sha256 -days 10000 \
  -subj '/CN=Otter Release/O=rokpolar/' \
  -addext 'basicConstraints=critical,CA:FALSE' \
  -addext 'keyUsage=critical,digitalSignature' \
  -addext 'extendedKeyUsage=critical,codeSigning' \
  -keyout key.pem -out otter-release.cer
/usr/bin/openssl pkcs12 -export -inkey key.pem -in otter-release.cer -name 'Otter Release' -out otter-release.p12
/usr/bin/openssl x509 -in otter-release.cer -noout -fingerprint -sha1
```

`otter-release.p12`를 백업한 뒤 암호화하지 않은 `key.pem`은 지웁니다. 마지막 명령이 보여 주는 SHA-1은 CI의 서명 확인 단계에 나오는 값과 같아야 하므로 함께 적어 둡니다.

CI 서명에 필요한 저장소 Secrets:

| 이름 | 값 |
| --- | --- |
| `OTTER_MACOS_CERTIFICATE_BASE64` | `.p12` 파일의 base64(`base64 -i otter-release.p12`) |
| `OTTER_MACOS_CERTIFICATE_PASSWORD` | `.p12` 비밀번호 |

## 권한·컴포넌트

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| 권한 | ✅ | `INTERNET`은 ADB `127.0.0.1` 루프백과 로컬 Wi-Fi(TLS 1.3)에 씁니다. Wi-Fi 탐색·잠금에 `ACCESS_NETWORK_STATE`, `ACCESS_WIFI_STATE`, `WAKE_LOCK`, `CHANGE_WIFI_MULTICAST_STATE`를 쓰고, `CAMERA`는 QR 스캔을 누를 때와 연결 중에 태블릿 카메라를 켤 때만, `RECORD_AUDIO`는 연결 중에 태블릿 마이크를 켤 때만 요청합니다. 백그라운드 촬영·녹음과 포그라운드 서비스는 없습니다. 외부 서버에 접속하는 코드는 없습니다 |
| 내보낸 컴포넌트 | ✅ | `MainActivity`(런처·USB 액세서리 인텐트)만 exported. `SettingsActivity`는 비공개 |
| 소켓 노출 | ✅ | ADB 수신 소켓은 `127.0.0.1`에만 바인드하고 루프백이 아닌 연결은 거부합니다. Wi-Fi는 태블릿이 호스트의 고정 SPKI 핀을 검증해 발신 연결합니다 |
| USB 사용자 동의 | ✅ | AOA는 Android 시스템 액세서리 대화상자, ADB는 USB 디버깅 승인 대화상자를 씁니다 |
| AOA 식별 문자열 | ✅ | 설명 `Otter USB Display`, URI 없음 |
| 백업 | ✅ | `allowBackup=false`(API 29–30)와 모든 항목을 제외한 `dataExtractionRules`(API 31+). 설정과 Wi-Fi 신뢰 정보는 기기 밖으로 나가지 않습니다 |
| 자격 증명 저장 | ✅ | Wi-Fi 페어링 비밀은 Android Keystore로 보호하고 백업에서 제외합니다. 계정이나 외부 토큰은 없습니다 |

## 공개 저장소 정보

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| 개인정보 안내 | ✅ | [PRIVACY.md](PRIVACY.md). 개발자나 외부 서버로 보내는 개인 데이터가 없습니다(분석·광고·충돌 보고 SDK 없음). 태블릿 카메라 영상과 마이크 소리는 사용자의 컴퓨터로만 갑니다. 스토어용 별도 URL은 필요 없습니다 |
| 라이선스 | ✅ | 저장소는 [MIT](../LICENSE)(2026-12-04 결정). Android 앱은 설정 › 오픈소스 라이선스에서 AndroidX·Material 등 Apache-2.0 고지를 보여 줍니다 |
| 호스트 필요 안내 | ⚠️ | 데스크톱 호스트가 없으면 앱은 대기 화면만 보여 줍니다. 릴리스 노트와 README 첫 화면에 "컴퓨터용 Otter와 함께 쓰는 앱"임을 적습니다 |

## 태블릿·대화면

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| 방향·세로 모드 | ✅ | 대기 중에는 자유 회전하고, 연결하면 그때의 가로·세로로 고정합니다(`SCREEN_ORIENTATION_LOCKED`). 위아래로 뒤집을 때만 잠시 풀어 180도 회전합니다(`RotationLock`, 에뮬레이터에서만 확인). Mac(TB710FU, Galaxy A17)과 Windows(TB710FU)에서 실기 확인 |
| 다중 창·크기 변경 | ✅ | `configChanges`를 보강했습니다. Galaxy A17 자유 창, TB710FU 분할 화면 실기 확인 |
| 스타일러스 | ✅ | 필압·기울기·호버·지우개 전송, 로컬 잉크 미리보기 |
| 키보드·마우스 | ❓ | 태블릿에 연결한 외부 입력 장치 동작은 미확인 |

## 태블릿 카메라(Ubuntu)

에뮬레이터와 자동 테스트로만 확인했습니다. 아래를 실기로 확인하기 전에는 릴리스 노트에 "확인하지 않음"으로 적습니다.

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| 가상 카메라가 회의 앱에 보임(C0) | ❓ | Secure Boot를 켠 Ubuntu 24.04·26.04에서 [`check_ubuntu_camera.py`](../scripts/bench/check_ubuntu_camera.py)로 Chrome, Firefox, Zoom, Discord, OBS와 OBS 가상 카메라 공존을 확인합니다. Chrome이나 Firefox에서 보이지 않으면 카메라를 배포하지 않습니다 |
| 화면과 동시 사용(C1) | ❓ | 실제 태블릿에서 720p 24 fps 이상, 카메라 지연 중앙값 200 ms 이하, 터치 지연 증가 p95 20 ms 이하, 10분 동안 화면 fps 저하 10% 이하 |
| 설치 → 준비 → Chrome 회의 → 끄기 | ❓ | 깨끗한 Ubuntu에 `.deb`를 설치해 1회 확인합니다. 설치만으로 관리자 암호를 묻거나 모듈을 불러오지 않아야 합니다 |
| 끄기와 해제 | ❓ | 태블릿 끄기 버튼, 연결 끊기, 케이블 뽑기, 홈 버튼, 화면 잠금 뒤 태블릿 카메라 표시등이 바로 꺼지고, 1초 안에 Otter가 `/dev/video*`를 놓습니다 |
| 방향 | ❓ | 전면·후면을 가로·세로·거꾸로 들고 바로 서는지, 전면 영상의 글자가 반전되지 않는지 확인합니다 |
| `.deb` 제거 | ❓ | `/etc/modules-load.d/otter-camera.conf`와 `/etc/modprobe.d/otter-camera.conf`가 남지 않습니다 |

## 태블릿 마이크(Ubuntu)

태블릿 쪽은 에뮬레이터로, 가상 마이크는 Ubuntu 24.04·26.04 컨테이너의 실제 PipeWire로만 확인했습니다. 아래를 실기로 확인하기 전에는 릴리스 노트에 "확인하지 않음"으로 적습니다.

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| 가상 마이크가 회의 앱에 보이고 들림(M0) | ❓ | Ubuntu 24.04·26.04 GNOME에서 [`check_ubuntu_mic.py`](../scripts/bench/check_ubuntu_mic.py)로 Chrome, Firefox(snap), Zoom, Discord, OBS를 확인합니다. 끝난 뒤 목록에서 사라져야 합니다. Chrome이나 Firefox에서 보이지 않으면 마이크를 배포하지 않습니다 |
| 30분 연속 사용(M1) | ❓ | 실제 태블릿을 USB와 Wi-Fi로 연결해 30분 녹음합니다. 끊김과 튀는 소리가 없고 처음과 끝의 지연이 같아야 합니다. 지연 중앙값 150 ms 이하를 목표로 합니다 |
| 화면·터치·카메라와 동시 사용(M2) | ❓ | 카메라와 마이크를 함께 켜고 10분 동안 터치 지연 증가 p95 20 ms 이하, 화면 fps 저하 10% 이하. 입 모양과 소리의 차이도 봅니다 |
| 끄기와 해제 | ❓ | 태블릿 끄기 버튼, 연결 끊기, 케이블 뽑기, 홈 버튼, 화면 잠금, 권한 거두기 뒤 태블릿 마이크 표시등이 바로 꺼지고, 1초 안에 `Otter Microphone`이 사라집니다 |
| 다른 앱과의 충돌 | ❓ | 태블릿에서 전화나 다른 녹음 앱을 쓰거나 빠른 설정에서 마이크를 차단하면 마이크가 꺼지고 이유가 나오며, 화면과 카메라는 유지됩니다 |
| 울림 | ❓ | 컴퓨터 스피커를 쓸 때와 헤드폰을 쓸 때 상대방에게 들리는 소리를 비교합니다 |

## 안정성·진단

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| 충돌 보고 | ❓ | 외부 충돌 보고 SDK가 없습니다(로컬 우선 원칙). 스토어 통계도 없으므로 GitHub Issue와 진단 내보내기에 의존합니다 |
| 진단 | ✅ | Android 설정 화면에서 최근 연결 기록(200줄)을 공유 시트로 내보내고, 데스크톱 호스트는 진단을 복사합니다. 외부로 자동 전송하지 않습니다 |

## 데스크톱 호스트

| 플랫폼 | 상태 | 내용 |
| --- | --- | --- |
| macOS | ✅ | CI DMG(자체 서명 인증서, 공증 없음)를 그대로 올립니다(2026-12-04 결정). Apple Silicon 전용(arm64), macOS 14 이상. DMG를 열면 Otter를 응용 프로그램 폴더로 끌어 놓는 창이 나옵니다(`apple/scripts/dmg-window.swift`). 사용자는 처음 한 번 개인정보 보호 및 보안 › 그래도 열기로 엽니다(README, 릴리스 노트). 1.2.0 이하는 임시 서명이라, 거기서 업데이트하면 화면 기록·손쉬운 사용·로컬 네트워크 권한을 한 번 더 허용해야 합니다. 권한 버튼을 누르면 앱이 이전 서명에 묶인 화면 기록·손쉬운 사용 기록을 지우고 새로 묻습니다. 그 뒤로는 같은 인증서로 서명해 유지합니다([macOS 서명 인증서](#macos-서명-인증서)). 비공개 CGVirtualDisplay API를 써서 Mac App Store에는 낼 수 없습니다 |
| Windows | ✅ | CI x64 설치 파일(.NET·Python·FFmpeg·adb·가상 디스플레이 드라이버 포함, `windows/installer`)을 코드 서명 없이 올립니다(2026-12-06 결정, #63). SmartScreen 경고는 **추가 정보 → 실행**으로 넘깁니다(README, 릴리스 노트). Smart App Control이 켜진 Windows 11은 지원하지 않습니다. 동봉한 도구의 버전과 SHA-256은 `windows/installer/build.ps1`에서 올립니다. Wi-Fi 키는 앱이 .NET으로 만듭니다. Windows 11에서 설치한 앱과 TB710FU를 USB로 연결해 확인했습니다(2026-12-24). 드라이버 신규 설치·제거는 CI에서만 확인했고, 깨끗한 PC와 Windows 10은 아직 확인하지 않았습니다 |
| Ubuntu | ✅ | `.deb`(1.1.1)를 첨부합니다. Ubuntu 26.04 GNOME Wayland 실제 PC에서 USB 미러링, 오른쪽 확장, 탭, 케이블 재연결을 확인했습니다(2026-12-09). Ubuntu 24.04와 실제 무선망 Wi-Fi 연결은 아직 확인하지 않았습니다. 알려진 문제 2개(공유 중 화면 잠금, 배율 150% 확장)와 미확인 항목은 릴리스 노트에 적습니다 |
