<img src="docs/logo.svg" alt="Otter 로고" width="96" align="right">

# Otter

Android 태블릿을 USB 케이블 하나로 컴퓨터의 보조 모니터이자 펜 입력 장치로 바꾸는 오픈소스 앱입니다.

![Swift](https://img.shields.io/badge/Swift-5.9-F05138?logo=swift&logoColor=white)
![Kotlin](https://img.shields.io/badge/Kotlin-Android_10+-7F52B0?logo=kotlin&logoColor=white)
![C#](https://img.shields.io/badge/C%23-.NET_8_WPF-512BD4?logo=dotnet&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)
![GTK](https://img.shields.io/badge/GTK_4-libadwaita-4A86CF?logo=gtk&logoColor=white)
![Meson](https://img.shields.io/badge/Meson-build-39207B?logo=mesonbuild&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)

[주요 기능](#주요-기능) · [시스템 구조](#시스템-구조) · [설치](#설치) · [사용 방법](#사용-방법) · [기술 스택](#기술-스택) · [레포지토리 구조](#레포지토리-구조) · [기타](#기타)

컴퓨터가 화면을 H.264로 인코딩해 USB로 보내면 태블릿이 하드웨어로 디코딩해 보여 주고, 태블릿의 터치와 펜 입력은 컴퓨터의 마우스·펜 입력으로 돌아옵니다.
macOS, Windows, Ubuntu 호스트가 같은 바이트 형식의 프로토콜을 쓰므로 태블릿 앱 하나로 세 운영체제를 모두 지원합니다.
Otter는 화면 표시와 입력 전달만 맡는 사이드카 전용 앱이며, 생산성 기능은 범위 밖입니다.

## 주요 기능

- **화면 확장과 미러링** — 태블릿을 컴퓨터의 두 번째 모니터로 쓰거나(확장), 같은 화면을 그대로 비춥니다(미러링). 확장 모드에서는 화면 배치도에서 태블릿을 왼쪽·오른쪽·위·아래로 드래그해 놓을 수 있습니다.
- **터치와 펜으로 컴퓨터 조작** — 손가락과 펜 입력이 컴퓨터의 포인터가 됩니다. 두 손가락 스크롤(관성 포함)과 오른쪽 클릭 제스처, 펜 옆 버튼 우클릭을 지원하고, macOS에서는 펜 필압과 기울기도 전달됩니다. 터치 모드는 전체 / 펜만 / 끔 중에서 고릅니다.
- **필기에 맞춘 저지연 표시** — 하드웨어 H.264 디코딩과 로컬 잉크 미리보기(모션 예측)로 펜 지연을 줄입니다. 해상도(태블릿 기준 또는 고정 3종), 주사율(30/60fps), 비트레이트(8/18/30Mbps)를 고를 수 있습니다.
- **USB 디버깅 없이 연결** — macOS에서는 USB Accessory(AOA)로 USB 디버깅을 끈 채 연결할 수 있습니다. ADB 연결은 모든 호스트에서 쓸 수 있습니다.
- **다양한 기기 형태** — 세로로 들면 세로 디스플레이를 만들고, 분할 화면이나 자유 창 크기에 맞춰 화면을 구성하며, 연결이 끊기면 자동으로 다시 연결합니다.

> 실제 실행 화면 사진은 아직 저장소에 없어서 싣지 않았습니다. 기능별 지원 현황은 [플랫폼 기능 매트릭스](docs/CAPABILITY-MATRIX.md)에서 볼 수 있습니다.

## 시스템 구조

![Otter 시스템 구조](docs/architecture.svg)

호스트와 태블릿은 USB 위에서 길이 접두 바이너리 패킷(리틀 엔디언)으로 통신합니다. 세 호스트의 구현이 같은 계약을 지키며, 공용 테스트 벡터(`protocol/vectors/v1.json`)로 검증합니다.

- **패킷**: 태블릿 → 호스트는 `HELLO`(창 크기·dpi), `TOUCH`, `GESTURE`, 호스트 → 태블릿은 `CAPS`, `CONFIG`(SPS/PPS), `FRAME`(H.264 NAL).
- **ADB 전송**: 태블릿 앱이 `127.0.0.1:27183`에서 대기하고, 호스트가 `adb forward`로 접속합니다. 포워딩 전과 HELLO 직후 두 번, 포트를 연 소켓의 uid가 Otter 앱인지 확인해 다른 앱이 끼어드는 것을 막습니다.
- **AOA 전송**: macOS가 IOKit으로 태블릿을 액세서리 모드로 전환하고 USB 스트림으로 같은 패킷을 주고받습니다.
- **macOS 호스트**: Swift 패키지 `SidecarHost`가 ScreenCaptureKit으로 캡처하고 VideoToolbox로 인코딩하며, 비공개 CGVirtualDisplay API로 가상 디스플레이를 만듭니다.
- **Windows·Ubuntu 호스트**: 공용 Python 사이드카(`sidecar_host`)가 캡처·인코딩·ADB·입력 주입을 맡고, WPF와 GTK 4 앱이 이를 실행하는 화면입니다.

자세한 규칙은 [USB 디스플레이 프로토콜 v1](docs/PROTOCOL.md)에 있습니다.

## 설치

Windows 10/11 (x64)에서는 아래 순서로 설치합니다. macOS DMG와 Android APK는 [GitHub Releases](https://github.com/rokpolar/otter/releases)에서 받습니다.

**winget** (패키지가 게시된 뒤부터 동작합니다)

```powershell
winget install rokpolar.Otter
```

**직접 받기.** 같은 릴리스 페이지에서 `Otter-vX.Y.Z-windows-x64.zip`을 받아 풀고 `Otter.exe`를 실행합니다. ZIP에는 .NET 런타임이 들어 있습니다. Python 3.10+, `adb`, `gdigrab`과 `libx264`가 있는 FFmpeg는 PATH에 따로 둡니다. 호스트별 안내는 [Windows 호스트](docs/SIDECAR-HOSTS.md#windows-1011)에 있습니다.

서명이 없는 빌드는 SmartScreen이 "Windows의 PC 보호"라고 경고할 수 있습니다. **추가 정보**를 누른 다음 **실행**을 고릅니다. Smart App Control이 켜진 Windows 11은 서명되지 않은 앱을 막으므로 지원하지 않습니다.

**파일 확인.** 같은 릴리스의 `SHA256SUMS.txt`와 비교합니다. PowerShell의 해시는 대문자이고 목록은 소문자입니다.

```powershell
(Get-FileHash .\Otter-vX.Y.Z-windows-x64.zip -Algorithm SHA256).Hash
```

GitHub CLI로 이 저장소의 `release` 워크플로가 그 파일을 만들었는지 확인합니다. DMG와 APK도 같은 명령으로 확인합니다.

```powershell
gh attestation verify .\Otter-vX.Y.Z-windows-x64.zip --repo rokpolar/otter
```

`vX.Y.Z`는 내려받은 파일 이름의 버전으로 바꿉니다.

## 사용 방법

설치 파일은 [설치](#설치)를 따릅니다.
Ubuntu 호스트는 실기 검증을 마친 뒤 릴리스에 추가할 예정이라, 지금은 아래처럼 소스에서 빌드합니다.

**1. 태블릿 앱 설치** (JDK 17, Android SDK 36)

```bash
cd android
./gradlew :app:installDebug   # Windows: .\gradlew.bat :app:installDebug
```

**2. 호스트 실행**

```bash
# macOS 14+ (Apple Silicon, Swift 도구 필요)
bash apple/scripts/bundle.sh && open apple/.build/Otter.app

# Ubuntu 24.04+ (의존 패키지는 docs/SIDECAR-HOSTS.md 참고)
meson setup linux/build linux && meson install -C linux/build   # 이후 앱 목록에서 Otter 실행
```

```powershell
# Windows 10/11 (.NET 8 SDK, Python 3.10+, adb, FFmpeg 필요)
dotnet build windows/Otter.sln -c Release
```

**3. 연결**

1. 태블릿에서 USB 디버깅을 켭니다(macOS AOA 연결이면 생략). 데이터 전송 케이블로 컴퓨터와 연결하고 컴퓨터를 허용합니다.
2. 태블릿에서 Otter를 열고, 호스트 앱에서 화면 모드(확장/미러링)와 해상도를 선택합니다.
3. macOS는 **화면 기록**과 **손쉬운 사용** 권한을 허용합니다.

**참고**

- Mac DMG는 공증하지 않았습니다. 처음 한 번 시스템 설정 › 개인정보 보호 및 보안에서 **그래도 열기**를 누르세요.
- Samsung 기기는 **자동 차단**을 끄지 않으면 앱 설치와 ADB가 막힙니다.
- Windows 확장 모드는 서명된 가상 디스플레이(IDD) 드라이버가 따로 필요합니다.
- 호스트별 설치와 문제 해결은 [플랫폼별 호스트 안내](docs/SIDECAR-HOSTS.md), 배포 절차는 [릴리스 체크리스트](docs/RELEASE-CHECKLIST.md)를 참고하세요.

## 기술 스택

| 영역 | 기술 | 사용처 |
| --- | --- | --- |
| Android 앱 | Kotlin, Material, MediaCodec, `input-motionprediction` | H.264 디코딩, 터치·펜 입력, 잉크 미리보기 |
| macOS 호스트 | Swift 5.9, ScreenCaptureKit, VideoToolbox, IOKit(C/Obj-C) | 캡처, 인코딩, AOA, 가상 디스플레이 |
| Windows 호스트 | C# / .NET 8 WPF, Python, FFmpeg(gdigrab, libx264) | UI, 캡처·인코딩, 입력 주입 |
| Ubuntu 호스트 | Python, GTK 4 / libadwaita, GStreamer, PipeWire, Meson | UI, 캡처·인코딩, 설치 |
| 공용 사이드카 | Python 3.10+, ADB | Windows·Ubuntu의 프로토콜·전송·입력 |
| CI/CD | GitHub Actions | 플랫폼별 빌드·테스트, 태그 릴리스 |

## 레포지토리 구조

- [`android/`](android) — 태블릿 수신 앱(Gradle, Kotlin)
- [`apple/`](apple) — macOS 호스트 앱, `SidecarHost` Swift 패키지, 번들·DMG 스크립트
- [`windows/`](windows) — WPF 앱과 사이드카 연동, 스모크 테스트
- [`linux/`](linux) — GTK 4 앱과 Meson 설치 설정
- [`sidecar_host/`](sidecar_host) — Windows·Ubuntu 공용 Python 호스트
- [`protocol/`](protocol) — 세 구현이 공유하는 프로토콜 테스트 벡터
- [`scripts/`](scripts) — 성능 벤치마크 도구
- [`docs/`](docs) — 프로토콜, 기능 매트릭스, 벤치마크, 릴리스, 다국어, 개인정보 문서

## 기타

- 라이선스: [MIT](LICENSE). Android 앱의 오픈소스 고지는 앱 설정 › 오픈소스 라이선스에서 볼 수 있습니다.
- 배포: [GitHub Releases](https://github.com/rokpolar/otter/releases)로 배포하며 앱 스토어에는 올리지 않습니다. Windows는 패키지가 게시된 뒤 `winget install rokpolar.Otter`로 같은 ZIP을 설치할 수 있습니다.
- Windows 확장 모드 검증에는 [Virtual Display Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver)를 사용했습니다.
- 개발: [rokpolar](https://github.com/rokpolar)
