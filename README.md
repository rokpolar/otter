# Otter

Android 태블릿을 USB로 연결해 컴퓨터의 화면을 확장하거나 미러링하는 앱입니다.
컴퓨터에서 Otter를 열어 화면 모드와 해상도를 선택하고, 태블릿에서 터치나 펜으로 조작합니다.

| 플랫폼 | 역할과 실행 방법 |
| --- | --- |
| macOS 14 이상(Apple Silicon) | 화면 공유 호스트. DMG를 받거나 아래 명령으로 앱을 빌드해 엽니다. |
| Android 10 이상 | 태블릿 수신기. APK를 설치하고 Otter를 엽니다. |
| Windows 10/11 | WPF 호스트. Windows에서 .NET 8로 빌드합니다. |
| Ubuntu 24.04 | GTK 호스트. Meson으로 설치한 뒤 앱 목록에서 Otter를 엽니다. |

설치 파일은 [GitHub Releases](https://github.com/rokpolar/otter/releases)에서 받습니다. 앱 스토어에는 올리지 않습니다.
Android에서는 내려받은 APK를 열고, 처음 한 번 브라우저나 파일 앱에 "출처를 알 수 없는 앱 설치"를 허용합니다.
Samsung 기기(One UI 6 이상)는 **자동 차단**이 켜져 있으면 Galaxy Store 밖의 앱 설치와 USB 케이블 명령(ADB)을 막습니다. 설정 › 보안 및 개인정보 보호 › 자동 차단을 끈 뒤 설치하세요.

Mac DMG는 Apple 공증을 받지 않았습니다. Otter.app을 응용 프로그램 폴더로 옮긴 뒤 처음 한 번은 이렇게 엽니다.

1. Otter를 열면 Apple이 악성 코드 여부를 확인할 수 없다는 창이 뜹니다. **완료**를 누릅니다.
2. 시스템 설정 › 개인정보 보호 및 보안 아래쪽의 **그래도 열기**를 누르고 암호로 확인합니다. macOS 14에서는 Finder에서 Otter를 우클릭 › **열기**로도 됩니다.

"손상되었다"는 창이 뜨면 터미널에서 `xattr -dr com.apple.quarantine /Applications/Otter.app`을 실행한 뒤 다시 엽니다.

임시 서명(ad-hoc)이라 새 버전으로 바꾸면 화면 기록·손쉬운 사용 권한을 다시 허용해야 할 수 있습니다.

## Mac과 Android 연결

Mac에 Swift 도구와 Android SDK Platform Tools를 설치합니다. 태블릿에서 USB 디버깅을 켠 뒤 데이터 전송을 지원하는 케이블로 연결하고 이 Mac을 허용합니다.

```bash
bash apple/scripts/bundle.sh
open apple/.build/Otter.app
```

태블릿 앱을 소스에서 설치하려면 JDK 17과 Android SDK 36을 준비합니다.

```bash
cd android
./gradlew :app:installDebug
```

Windows PowerShell에서는 `.\gradlew.bat :app:installDebug`를 실행합니다.

태블릿에서 Otter를 열고 Mac에서 화면 기록을 허용합니다. 터치와 펜 입력에는 손쉬운 사용 권한이 필요합니다.
확장 모드에서는 Mac 앱의 화면 배치도에서 태블릿을 드래그할 수 있습니다.
PDF에 필기하려면 PDF 창을 태블릿으로 옮기고 해당 앱에서 펜 도구를 선택하세요.

Mac의 AOA 연결(USB 디버깅 없이 연결)은 USB 2.0 속도에서 동작합니다. USB 3 단자 태블릿(예: Lenovo TB710FU)을 Mac에 직접 꽂으면 화면이 오지 않을 수 있으니, USB 2.0 허브를 거치거나 ADB 연결을 쓰세요.

Windows와 Ubuntu의 확장 화면 드라이버, 캡처 도구와 설치 절차는 [플랫폼별 호스트 안내](docs/SIDECAR-HOSTS.md)를 참고하세요.

## Android 릴리스 빌드

Otter는 앱 스토어 없이 [GitHub Releases](https://github.com/rokpolar/otter/releases)로만 배포합니다.

```bash
cd android
./gradlew :app:assembleRelease -PrequireReleaseSigning=true
```

`android/secrets.properties`(git 제외)나 `OTTER_RELEASE_STORE_FILE`·`OTTER_RELEASE_STORE_PASSWORD`·`OTTER_RELEASE_KEY_ALIAS`·`OTTER_RELEASE_KEY_PASSWORD`
환경변수가 있으면 릴리스 키로 서명합니다. 키가 없으면 `-PrequireReleaseSigning=true` 때문에 미서명 APK 대신 빌드가 실패합니다.
이 키가 앱의 영구 서명 키입니다. 키가 바뀌면 사용자가 기존 앱을 지우고 다시 설치해야 하므로 저장소 밖에 백업하세요.
자세한 항목은 [GitHub 릴리스 체크리스트](docs/RELEASE-CHECKLIST.md)를 참고하세요.

## Mac 배포용 DMG

```bash
bash apple/scripts/release.sh
```

`apple/.build/Otter-<버전>.dmg`를 만듭니다. Otter는 공증하지 않은 DMG를 배포합니다(2026-12-04 결정). 사용자는 위의 "그래도 열기"로 처음 한 번 엽니다.
앱은 항상 강화된 런타임(hardened runtime)으로 서명합니다.

나중에 Apple Developer Program에 가입하면 같은 스크립트로 서명·공증·스테이플까지 할 수 있습니다.

```bash
xcrun notarytool store-credentials otter-notary --apple-id <Apple ID> --team-id <팀 ID>  # 앱 암호를 물어봅니다
OTTER_SIGNING_IDENTITY="Developer ID Application: <이름> (<팀 ID>)" OTTER_NOTARY_PROFILE=otter-notary \
  bash apple/scripts/release.sh
```

이때 DMG는 Gatekeeper 검사(`spctl`)를 통과해야 끝나고, 공증이 거부되면 원인 로그를 보여 주고 실패합니다.
`OTTER_REQUIRE_NOTARIZATION=1`이면 공증 자격 증명이 없을 때 실패합니다.

## 릴리스 만들기

`v1.0.0` 같은 버전 태그를 올리면 `release` 워크플로가 macOS DMG, Ubuntu `.deb`, Windows x64 zip, Android APK와
`SHA256SUMS.txt`를 모아 GitHub 릴리스 초안을 만듭니다. Android APK는 저장소 Secrets의 릴리스 키로 서명하고 `apksigner`로 검증하며, 키가 없으면 실패합니다.
CI의 DMG는 임시 서명이고 공증하지 않은 채 그대로 올립니다. 워크플로를 고치는 PR에서는 같은 빌드를 돌려 보되 릴리스는 만들지 않습니다.

## 문서

- [저장소 감사 보고서](docs/AUDIT.md) — 현재 구현, 기준선, 발견 사항
- [플랫폼 기능 매트릭스](docs/CAPABILITY-MATRIX.md)
- [USB 디스플레이 프로토콜 v1](docs/PROTOCOL.md)
- [다국어 지원](docs/LOCALIZATION.md) — 문자열 위치, 언어 추가 방법
- [제품 전략·목표 아키텍처·로드맵](docs/PRODUCT-STRATEGY.md)
- [성능 벤치마크 보고서](docs/BENCHMARKS.md)
- [GitHub 릴리스 체크리스트](docs/RELEASE-CHECKLIST.md)

## 라이선스

[MIT](LICENSE). Android 앱에 포함된 오픈소스 고지는 앱의 설정 › 오픈소스 라이선스에서 볼 수 있습니다.
