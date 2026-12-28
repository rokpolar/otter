<img src="docs/logo.svg" alt="Otter 로고" width="96" align="right">

# Otter

Android 태블릿을 USB 케이블이나 로컬 Wi-Fi로 컴퓨터의 보조 모니터이자 펜 입력 장치로 바꾸는 오픈소스 앱입니다.
Android 태블릿 앱은 컴퓨터용 Otter(macOS·Windows·Ubuntu)와 함께 쓰는 앱이므로 양쪽에 모두 설치해야 합니다.

![Swift](https://img.shields.io/badge/Swift-5.9-F05138?logo=swift&logoColor=white)
![Kotlin](https://img.shields.io/badge/Kotlin-Android_10+-7F52B0?logo=kotlin&logoColor=white)
![C#](https://img.shields.io/badge/C%23-.NET_8_WPF-512BD4?logo=dotnet&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)
![GTK](https://img.shields.io/badge/GTK_4-libadwaita-4A86CF?logo=gtk&logoColor=white)
![Meson](https://img.shields.io/badge/Meson-build-39207B?logo=mesonbuild&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)

[주요 기능](#주요-기능) · [시스템 구조](#시스템-구조) · [사용 방법](#사용-방법) · [기술 스택](#기술-스택) · [레포지토리 구조](#레포지토리-구조) · [기타](#기타)

컴퓨터가 화면을 H.264로 인코딩해 USB 또는 암호화된 로컬 Wi-Fi(TLS 1.3)로 보내면 태블릿이 하드웨어로 디코딩해 보여 주고, 태블릿의 터치와 펜 입력은 컴퓨터의 마우스·펜 입력으로 돌아옵니다.
macOS, Windows, Ubuntu 호스트가 같은 바이트 형식의 프로토콜을 쓰므로 태블릿 앱 하나로 세 운영체제를 모두 지원합니다.
Otter는 태블릿을 컴퓨터의 화면, 입력 장치, 웹캠으로 쓰는 사이드카 전용 앱이며, 생산성 기능과 헤드리스 리눅스 서버용 USB 콘솔([otter-cli](https://github.com/rokpolar/otter-cli))은 별도 프로젝트로 분리되어 있습니다.

## 주요 기능

- **화면 확장과 미러링** — 태블릿을 컴퓨터의 두 번째 모니터로 쓰거나(확장), 같은 화면을 그대로 비춥니다(미러링). 앱 창의 그림에서 태블릿을 컴퓨터의 왼쪽·오른쪽·위·아래로 드래그하면 확장, 겹쳐 놓으면 미러링입니다.
- **터치와 펜으로 컴퓨터 조작** — 손가락과 펜 입력이 컴퓨터의 포인터가 됩니다. 두 손가락 스크롤(관성 포함)과 오른쪽 클릭 제스처, 펜 옆 버튼 우클릭을 지원하고, macOS에서는 펜 필압과 기울기도 전달됩니다. 입력은 펜과 손 / 펜만 / 끄기 중에서 고릅니다.
- **필기에 맞춘 저지연 표시** — 하드웨어 H.264 디코딩과 로컬 잉크 미리보기(모션 예측)로 펜 지연을 줄입니다. 해상도(태블릿 기준, 긴 쪽 1920·2560 또는 고정 3종), 주사율(30/60fps), 비트레이트(8/18/30Mbps)를 고를 수 있습니다.
- **USB와 로컬 Wi-Fi 연결** — 모든 호스트에서 ADB USB 연결과 로컬 Wi-Fi(TLS 1.3, QR·여섯 자리 코드·USB 보조 등록, mDNS/UDP 탐색, 자동 재연결)를 지원합니다. macOS에서는 USB Accessory(AOA)로 USB 디버깅 없이 연결할 수도 있습니다.
- **태블릿 카메라를 웹캠으로(Ubuntu, 실기 확인 전)** — 연결 중에 태블릿에서 카메라를 켜면 회의 앱에서 웹캠으로 고를 수 있습니다. 기본은 꺼짐이고 태블릿에서만 켤 수 있습니다. [준비 방법](docs/SIDECAR-HOSTS.md#태블릿-카메라)
- **태블릿 마이크를 컴퓨터 마이크로(Ubuntu, 실기 확인 전)** — 연결 중에 태블릿에서 마이크를 켜면 회의 앱에서 `Otter Microphone`으로 고를 수 있습니다. 기본은 꺼짐이고 카메라와 따로 켜며, 관리자 암호나 추가 설치가 필요 없습니다. [사용 방법](docs/SIDECAR-HOSTS.md#태블릿-마이크)
- **다양한 기기 형태** — 세로로 들면 세로 디스플레이를 만들고, 분할 화면이나 자유 창 크기에 맞춰 화면을 구성하며, 연결이 끊기면 자동으로 다시 연결합니다.

> 실제 실행 화면 사진은 아직 저장소에 없어서 싣지 않았습니다. 기능별 지원 현황은 [플랫폼 기능 매트릭스](docs/CAPABILITY-MATRIX.md)에서 볼 수 있습니다.

## 시스템 구조

![Otter 시스템 구조](docs/architecture.svg)

호스트와 태블릿은 USB 또는 TLS 1.3 로컬 Wi-Fi 위에서 길이 접두 바이너리 패킷(리틀 엔디언)으로 통신합니다. 세 호스트의 구현이 같은 계약을 지키며, 공용 테스트 벡터(`protocol/vectors/v1.json`, `protocol/vectors/wifi_v1.json`)로 검증합니다.

- **패킷**: 태블릿 → 호스트는 `HELLO`(창 크기·dpi), `TOUCH`, `GESTURE`, 호스트 → 태블릿은 `CAPS`, `CONFIG`(SPS/PPS), `FRAME`(H.264 NAL). 태블릿 카메라는 `CAMERA_START`·`FRAME`·`STOP`으로, 마이크는 `MIC_START`·`DATA`·`STOP`으로 보냅니다.
- **ADB 전송**: 태블릿 앱이 `127.0.0.1:27183`에서 대기하고, 호스트가 `adb forward`로 접속합니다. 포워딩 전과 HELLO 직후 두 번, 포트를 연 소켓의 uid가 Otter 앱인지 확인해 다른 앱이 끼어드는 것을 막습니다.
- **AOA 전송**: macOS가 IOKit으로 태블릿을 액세서리 모드로 전환하고 USB 스트림으로 같은 패킷을 주고받습니다.
- **Wi-Fi 전송**: 호스트의 고정 SPKI 핀을 검증하는 TLS 1.3 연결 위에서 QR·여섯 자리 코드·USB 보조 등록과 HMAC-SHA-256 인증을 마친 뒤 같은 미디어/입력 패킷과 하트비트를 주고받습니다.
- **macOS 호스트**: Swift 패키지 `SidecarHost`가 ScreenCaptureKit으로 캡처하고 VideoToolbox로 인코딩하며, 비공개 CGVirtualDisplay API로 가상 디스플레이를 만듭니다.
- **Windows·Ubuntu 호스트**: 공용 Python 사이드카(`sidecar_host`)가 캡처·인코딩·ADB·Wi-Fi·입력 주입을 맡고, WPF와 GTK 4 앱이 이를 실행하는 화면입니다.

자세한 규칙은 [USB 디스플레이 프로토콜 v1](docs/PROTOCOL.md)과 [Wi-Fi 연결 프로토콜](docs/WIFI-PROTOCOL.md)에 있습니다.

## 사용 방법

[GitHub Releases (최신 버전)](https://github.com/rokpolar/otter/releases/latest)에서 컴퓨터용 파일과 태블릿용 Android APK를 하나씩 받아 설치합니다.

| 운영체제 | 설치 파일 | 설치 방법 |
| --- | --- | --- |
| **macOS** 14 이상 (Apple Silicon) | `Otter-<버전>-macos.dmg` | DMG를 열어 Otter를 응용 프로그램 폴더로 끌어 놓습니다. 공증하지 않은 앱이라 첫 실행 때 시스템 설정 › 개인정보 보호 및 보안에서 **그래도 열기**를 누릅니다. |
| **Windows** 10/11 (x64) | `Otter-<버전>-windows-x64-setup.exe` | 실행하면 .NET·Python·adb·FFmpeg·가상 디스플레이 드라이버까지 함께 설치됩니다. 코드 서명이 없어 SmartScreen 경고가 뜨면 **추가 정보 → 실행**을 누릅니다. Smart App Control이 켜진 Windows 11은 지원하지 않습니다. |
| **Ubuntu** 24.04 이상 | `otter_<버전>_all.deb` | 내려받은 폴더에서 `sudo apt install ./<파일명>`을 실행합니다. |
| **Android** 10 이상 (태블릿) | `Otter-<버전>-android.apk` | APK를 열고 출처를 알 수 없는 앱 설치를 허용합니다. Samsung 기기는 먼저 **자동 차단**을 끕니다. |

- 받은 파일은 같은 릴리스의 `SHA256SUMS.txt`에 적힌 SHA-256 해시와 비교해 확인할 수 있습니다.
- Ubuntu `.deb`의 버전은 앱 릴리스 버전과 따로 관리하므로 숫자가 다를 수 있습니다.
- Windows에서는 가상 디스플레이 드라이버를 설치할 때만 관리자 승인을 한 번 묻습니다([Windows 호스트 안내](docs/SIDECAR-HOSTS.md#windows-1011)).
- Ubuntu의 USB 실기 연결은 26.04 GNOME Wayland에서 확인했고, 24.04 실기는 아직 확인하지 않았습니다.

**소스에서 빌드하기**

릴리스 파일 대신 직접 빌드하려면 아래 순서를 따릅니다.

**1. 태블릿 앱 설치** (JDK 17, Android SDK 36)

```bash
cd android
./gradlew :app:installDebug   # Windows: .\gradlew.bat :app:installDebug
```

**2. 호스트 실행**

```bash
# macOS 14+ (Apple Silicon, Swift 도구 필요)
# 처음 한 번: 고정 인증서로 서명해 다시 빌드해도 화면 기록 등의 권한이 유지됩니다
bash apple/scripts/setup-local-signing.sh
bash apple/scripts/bundle.sh && open apple/.build/Otter.app

# Ubuntu 24.04+ (의존 패키지는 docs/SIDECAR-HOSTS.md 참고)
meson setup linux/build linux && meson install -C linux/build   # 이후 앱 목록에서 Otter 실행
```

```powershell
# Windows 10/11 (.NET 8 SDK, Python 3.10+, adb, FFmpeg 필요)
dotnet build windows/Otter.sln -c Release
# 설치 파일 만들기: build/installer/Otter-<버전>-windows-x64-setup.exe
powershell -ExecutionPolicy Bypass -File windows/installer/build.ps1
```

**3. 연결**

1. **USB:** 태블릿에서 USB 디버깅을 켭니다(macOS AOA 연결이면 생략). 데이터 전송 케이블로 컴퓨터와 연결하고 컴퓨터를 허용합니다.
2. **Wi-Fi:** 호스트에서 **코드 만들기**를 누르고, 태블릿에 숫자 여섯 자리를 입력하거나 QR 코드를 스캔한 뒤 컴퓨터에서 **허용**을 누릅니다.
3. 태블릿에서 Otter를 열고, 호스트 앱의 그림에서 태블릿을 옮겨 확장이나 미러링을 고릅니다. 해상도는 **설정**에 있습니다.
4. macOS는 **화면 기록**, **손쉬운 사용**(입력용), **로컬 네트워크**(Wi-Fi용) 권한을 허용합니다.

**참고**

- Samsung 기기의 **자동 차단**은 앱 설치뿐 아니라 ADB 연결도 막습니다.
- Windows 확장 모드는 가상 디스플레이(IDD) 드라이버를 씁니다. 설치 파일에 들어 있고, 소스에서 빌드하면 따로 설치합니다.
- Ubuntu GNOME에서 화면 공유 중 화면을 잠그면 세션이 끝날 수 있습니다. 화면을 잠그기 전에 공유를 멈추세요.
- Ubuntu GNOME에서 기본 모니터 배율이 150%일 때 확장하면 공유 중에 100%로 바뀝니다. 공유를 끝내면 150%로 돌아옵니다.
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

- 관련 프로젝트: 헤드리스 리눅스 서버용 초경량 USB 콘솔은 별도 저장소([otter-cli](https://github.com/rokpolar/otter-cli))로 분리되어 있습니다. Android 태블릿에 기존 Otter 앱과 함께 설치할 수 있고, AOA 식별자가 달라 USB 액세서리를 연결할 때 Android가 자동 실행할 앱이 구분됩니다.
- 라이선스: [MIT](LICENSE). Android 앱의 오픈소스 고지는 앱 설정 › 오픈소스 라이선스에서 볼 수 있습니다.
- 배포: [GitHub Releases](https://github.com/rokpolar/otter/releases)로만 배포하며 앱 스토어에는 올리지 않습니다.
- Windows 확장 모드 검증에는 [Virtual Display Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver)를 사용했습니다.
- 개발: [rokpolar](https://github.com/rokpolar)
