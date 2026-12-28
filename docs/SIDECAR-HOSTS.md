# Windows·Ubuntu 사이드카 호스트

Android 태블릿의 기존 Otter 화면을 USB 또는 Wi-Fi 보조 디스플레이로 사용합니다.
Mac은 기존 ScreenCaptureKit·VideoToolbox 호스트를 유지합니다. 새 호스트도 같은 버전 1의
HELLO·CONFIG·FRAME·TOUCH 패킷을 사용하므로 태블릿 앱을 호스트별로 바꿀 필요가 없습니다.
iPad는 지원 대상에 포함하지 않습니다.

## 공통 화면과 동작

창에는 컴퓨터와 태블릿을 그린 그림 하나, 상태 문장 하나, 주요 버튼 하나가 나옵니다. 태블릿 그림을 컴퓨터 옆에 놓으면 확장, 겹쳐 놓으면 미러링입니다. 나머지는 **설정**에 있습니다.
화면 확장/미러링, 왼쪽/오른쪽/위/아래 배치, 긴 쪽 1920(기기 비율, 기본)/긴 쪽 2560(기기 비율)/태블릿 설정/고정 해상도, 세로로 연결한 기기(스마트폰)는 세로 화면,
태블릿 설정/30/60 fps, 태블릿 설정/4/8/18/30 Mbps를 선택합니다.
첫 영상 프레임을 보낼 때까지 준비 단계가 문장으로 나옵니다.
Android의 준비 화면은 기존과 같이 실제 첫 프레임 표시 뒤 닫힙니다.

- Windows·Ubuntu의 USB 연결은 ADB입니다. AOA는 기존 Mac 호스트에서 계속 지원합니다.
- Windows·Ubuntu의 펜은 포인터 클릭·드래그로 동작합니다. 필압·기울기 주입은 Mac에서 지원합니다.
- 창을 닫거나 일시 정지하면 연결과 캡처를 정리합니다. 설정 변경은 이전 세션 정리가 끝난 뒤 적용합니다.
- 앱을 열면 바로 태블릿을 찾고, 태블릿이 연결되면 화면을 보냅니다. 멈추려면 **일시 정지**를 누릅니다.
- 시스템의 공유 표시·보안 화면·권한을 우회하지 않습니다. 앱은 드라이버·커널 모듈 설치와 보안 설정 변경을 자동 수행하지 않습니다. Windows 설치 파일은 선택한 경우에만 가상 디스플레이 드라이버를 설치합니다. Ubuntu의 [태블릿 카메라](#태블릿-카메라)는 사용자가 버튼을 누를 때만 이미 설치된 커널 모듈을 불러옵니다.
- 연결이 안 될 때는 **진단 정보 복사**를 누릅니다. 앱·OS 버전, 설정, 최근 연결 기록 200줄이 클립보드에 복사됩니다. 어디로도 자동 전송하지 않습니다. 태블릿은 **설정 › 진단 정보 › 공유**를 씁니다.

## Wi-Fi 연결 (W5)

1. 컴퓨터와 태블릿을 신뢰하는 같은 사설망에 연결합니다. 인터넷이 없는 휴대폰·컴퓨터 핫스팟도 가능합니다. 게스트망의 기기 간 통신 차단을 확인하세요.
2. 호스트에서 **코드 만들기**를 누릅니다. Wi-Fi 연결 받기가 켜지고 연결 방법이 Wi-Fi로 바뀝니다. Windows에서는 앱을 다시 열 때 저장된 연결 방법이 Wi-Fi이면 연결 받기가 자동으로 켜지고, USB이면 꺼진 상태로 시작합니다. 자동 선택은 VPN과 가상 브리지를 기본 제외합니다. 필요하면 **설정**에서 네트워크를 직접 고릅니다.
3. 2분 안에 태블릿 첫 화면에 숫자 여섯 자리를 입력합니다. 저장된 컴퓨터가 있으면 먼저 **새 컴퓨터**를 누릅니다. 페어링 중인 컴퓨터가 한 대면 자동으로 선택합니다. 목록에 없으면 #번호나 IP를 입력합니다. 다섯 번 틀리면 코드를 다시 만드세요. 컴퓨터 화면의 QR을 스캔하거나 `otter-pair:` 코드를 직접 전달해도 됩니다. 요청한 기기를 확인하고 컴퓨터에서 **허용**을 누릅니다. 네트워크 변경으로 주소가 바뀌면 코드를 다시 만드세요.
4. 다음부터는 태블릿에서 저장된 컴퓨터의 **연결**을 누릅니다. 연결을 기다리는 호스트에는 인증된 태블릿 한 대만 연결됩니다. 다른 태블릿이 연결되어 있거나 호스트가 일시 정지 상태면 사용 중으로 응답합니다.
5. 다시 연결할 때 자동 탐색이 안 되면 표시된 주소와 실제 포트를 씁니다. 같은 /24 망에서 `192.168.1.42`는 `#42`로도 입력할 수 있습니다. 혼잡 안내가 계속 나오면 4 Mbps·30 fps로 다시 시작할 수 있습니다. Windows FFmpeg는 다음 주기적 키 프레임에서 영상을 복구합니다.
6. 태블릿에서 **연결 끊기**를 누르면 스트리밍이 멈춥니다. 호스트의 저장된 태블릿에서 삭제하면 해당 기기의 연결을 끊고 다음 인증도 막습니다. 탐색과 수신을 모두 끄려면 설정에서 **Wi-Fi로 연결 받기**를 끄세요.

**USB로 등록**하려면 ADB로 연결한 뒤 설정에서 **Wi-Fi용으로 저장**을 누릅니다. 태블릿이 저장을 확인하면 저장된 태블릿에 나타나고, 케이블을 뽑으면 Wi-Fi로 연결할 수 있습니다. 이 기능을 지원하지 않는 태블릿은 기존 USB 연결을 유지합니다.

Windows 앱은 .NET과 사용자별 DPAPI를 사용합니다. Python에 암호화 패키지를 추가할 필요가 없습니다. Windows에서 CLI를 별도로 실행할 때는 `OTTER_WIFI_HELPER`에 설치된 Otter.exe 절대 경로를 지정합니다. Ubuntu에서 Secret Service가 없거나 잠겨 임시 보관 안내가 나오면 앱 종료 시 키와 등록 정보가 사라집니다. 키 모음을 잠금 해제한 뒤 앱을 다시 열고 페어링하세요.

### 방화벽과 탐색

Otter는 방화벽을 변경하지 않습니다. TCP 기본 포트 27184가 사용 중이면 화면에 표시된 대체 포트를 허용합니다. OTDC는 UDP 27185와 멀티캐스트 224.0.0.184를 사용합니다. 선택 기능인 mDNS(`_otter._tcp`, UDP 5353, python-zeroconf)가 없어도 OTDC와 주소 입력을 쓸 수 있습니다.

Windows에서는 **신뢰하는 개인 네트워크**에서만 관리자 PowerShell로 아래 예를 적용합니다. 변수에는 호스트를 실행하는 실제 python.exe 경로를 넣습니다. 설치 파일로 설치했다면 아래 경로 그대로입니다. Otter.exe나 py.exe 경로를 넣으면 수신 연결이 차단됩니다. 소스에서 빌드해 PC의 Python을 쓰면 같은 Python을 쓰는 다른 프로그램에도 적용되므로 공용 프로필로 확대하지 마세요.

```powershell
$python = "$env:LOCALAPPDATA\Programs\Otter\Runtime\python\python.exe"
New-NetFirewallRule -DisplayName 'Otter video' -Program $python -Direction Inbound -Action Allow -Profile Private -RemoteAddress LocalSubnet -Protocol TCP -LocalPort 27184
New-NetFirewallRule -DisplayName 'Otter discovery' -Program $python -Direction Inbound -Action Allow -Profile Private -RemoteAddress LocalSubnet -Protocol UDP -LocalPort 27185
```

Ubuntu에서 UFW를 쓰면 실제 인터페이스와 사설 대역으로 범위를 제한합니다. 예를 들어 `sudo ufw allow in on wlan0 from 192.168.1.0/24 to any port 27184 proto tcp`와 `sudo ufw allow in on wlan0 from 192.168.1.0/24 to any port 27185 proto udp`를 사용합니다. 핫스팟에서 멀티캐스트가 차단되면 QR이나 주소를 쓰세요.

### 로컬 제어

NDJSON으로 한 줄에 한 명령을 전달합니다. 예시는 `{"action":"sharing","value":true}`, `{"action":"invite"}`, `{"action":"start","options":{"transport":{"kind":"wifi"}}}`입니다.
`status` 응답과 변경 이벤트는 `state=wifi`의 `wifi` 객체입니다. `interface`의 value는 인터페이스 이름(자동은 빈 문자열), `approve`·`decline`은 현재 approval, `provision`은 usbToken, `revoke`는 peers 항목의 id입니다. `cancel`은 초대를 취소합니다. `disconnect`, `lower`, `pause`, `quit`에는 값이 필요 없습니다. 초대가 담긴 이벤트를 로그에 저장하지 마세요.

## 설치 파일

Windows 호스트는 [GitHub Releases](https://github.com/rokpolar/otter/releases)의 `Otter-<버전>-windows-x64-setup.exe`로 받습니다.
같은 릴리스의 `SHA256SUMS.txt`로 내려받은 파일을 확인할 수 있습니다.
실행하면 앱과 .NET·Python·FFmpeg·adb가 함께 설치됩니다. 인터넷 연결은 필요 없습니다.

- **가상 디스플레이 드라이버**(화면 확장용)는 기본으로 선택되어 있고, 이때만 관리자 승인을 한 번 묻습니다. 거절해도 미러링은 쓸 수 있고, 설치 파일을 다시 실행하면 추가할 수 있습니다.
- 같은 드라이버가 이미 있으면 그대로 씁니다. Otter를 제거할 때는 Otter가 설치한 드라이버만 함께 제거합니다.
- 가상 모니터는 평소에 꺼져 있고, 화면을 확장할 때만 Otter가 켭니다. 연결이 끝나고 15초가 지나거나 Otter를 닫으면 다시 끕니다. 잠깐 끊겼다 다시 연결될 때는 켜 두므로 창 위치가 유지됩니다.
- 설치 위치는 `%LOCALAPPDATA%\Programs\Otter`이고, 함께 설치한 도구는 그 안의 `Runtime`에만 있습니다. PATH나 PC에 이미 있는 Python·FFmpeg·adb는 바꾸지 않습니다.
- 새 버전은 설치 파일을 다시 실행해 덮어씁니다. 실행 중인 Otter는 화면 배치를 되돌린 뒤 닫힙니다.
- **설정 › 앱**에서 제거합니다. 설정과 저장된 태블릿은 남습니다.
- 동봉한 프로그램의 라이선스는 설치 폴더의 `THIRD-PARTY.txt`에 있습니다.

Windows 설치 파일은 코드 서명 없이 배포합니다(2026-12-06 결정, #63).

- **SmartScreen:** 처음 실행할 때 "Windows의 PC 보호" 경고가 뜨면 **추가 정보 → 실행**을 누릅니다.
- **Smart App Control:** 켜진 Windows 11에서는 서명되지 않은 설치 파일과 `Otter.exe`가 차단되며 지원하지 않습니다. 특정 앱만 허용하는 방법이 없어, 쓰려면 Windows 보안 › 앱 및 브라우저 컨트롤에서 Smart App Control을 꺼야 합니다.

Ubuntu 호스트는 [GitHub Releases](https://github.com/rokpolar/otter/releases)의 `otter_<패키지 버전>_all.deb`로 받습니다.
`.deb` 버전은 앱 릴리스 태그와 별도로 관리합니다. 같은 릴리스의 `SHA256SUMS.txt`로 파일을 확인할 수 있습니다.

## Wi-Fi 고해상도

기본값은 태블릿과 호스트 모두 긴 쪽 1920, Wi-Fi 30 fps, 8 Mbps입니다. 더 선명하게 쓰려면 **양쪽**을 올립니다.

1. 태블릿 설정의 **Wi-Fi 화면 › 해상도**에서 **긴 쪽 2560**이나 **이 태블릿과 같음**을 고릅니다.
2. 호스트 설정의 **해상도**에서 **긴 쪽 2560**이나 **태블릿에 맞춤**을 고릅니다.

실제 해상도는 둘 중 작은 쪽입니다. 한쪽만 올려 줄어들면 호스트 설정의 해상도 아래와 태블릿의 연결 조작 패널에 이유가 나옵니다.

| 항목 | 규칙 |
| --- | --- |
| 태블릿 비트레이트 | 직접 고르지 않았으면 Wi-Fi 요청 크기가 1920을 넘을 때 18 Mbps, 아니면 8 Mbps입니다. |
| Mac 비트레이트 | Wi-Fi에서 직접 고르지 않았으면 긴 쪽 2560·태블릿에 맞춤일 때 태블릿 값을 따르고, 그 밖에는 8 Mbps입니다. |
| Windows·Ubuntu 비트레이트 | 기본값이 태블릿에 맞춤이라 태블릿 값을 따릅니다. |
| 직접 고른 비트레이트 | 해상도를 바꿔도 그대로입니다. |

이 버전 이전의 태블릿 앱은 해상도와 관계없이 기본 8 Mbps를 요청합니다. 글자가 뭉개지면 호스트에서 18 Mbps 이상을 고릅니다.
5 GHz Wi-Fi에서 해상도별 fps·지연·끊김은 아직 측정하지 않았습니다.

## Windows 10/11

### 필요한 구성

설치 파일을 쓰면 아래 항목이 모두 들어 있습니다. 소스에서 빌드할 때만 직접 설치합니다.
다른 실행 파일을 쓰려면 `OTTER_PYTHON`, `OTTER_ADB`, `OTTER_FFMPEG`에 경로를 지정합니다.

1. Python 3.10 이상. `py -3` 또는 `python`으로 실행할 수 있어야 합니다.
2. Android SDK platform-tools의 `adb.exe`를 PATH에 추가합니다.
3. `gdigrab` 입력과 `libx264` 인코더가 포함된 FFmpeg를 설치하고 PATH에 추가합니다.
4. **화면 확장**에는 서명된 Windows Indirect Display Driver와 활성화된 가상 모니터 한 대가 필요합니다.
   드라이버는 Windows 설정에 나타나는 해상도 중 선택한 해상도를 지원해야 합니다. 기본값은 긴 쪽 1920에 기기 비율이라, 16:10 태블릿이면 1920×1200, 16:9 태블릿이면 1920×1080입니다. 그 밖의 선택지는 긴 쪽 2560(16:10 태블릿이면 2560×1600), 태블릿 해상도, 1920×1200, 1600×1000, 1280×800입니다. 기기를 세로로 들고 연결하면 같은 크기를 세로로 돌려 씁니다(예: 1200×1920). 이때는 드라이버가 세로 해상도도 제공해야 합니다.
   미러링은 가상 디스플레이 드라이버 없이 기본 모니터를 공유합니다.

앱이 직접 드라이버를 설치하거나 미서명 드라이버 테스트 모드를 활성화하지는 않습니다.
가상 드라이버가 없다면 확장 모드에 필요한 구성 안내가 표시됩니다.
가상 모니터가 꺼져 있으면 Otter가 연결할 때 켜고 끝나면 끕니다. Windows 설정에서 직접 켜 둔 가상 모니터는 끄지 않고 원래 배치로 되돌립니다. 항상 켜 두었던 가상 모니터를 자동으로 바꾸려면 Windows 설정 → 시스템 → 디스플레이에서 그 모니터를 고르고 ‘이 디스플레이 연결 끊기’를 한 번 선택합니다.
이후 앱에서 해상도와 배치를 임시 적용하며, 연결 종료 시 앱이 적용한 배치가 그대로인 경우 원래 상태로 복구합니다.
앱은 드라이버 설명에 Virtual/Indirect/IDD/spacedesk가 표시되는 보조 어댑터만 자동 선택하고 물리 모니터를 재사용하지 않습니다.
가상 어댑터가 여러 개면 자동으로 고르지 않습니다.
원래 모니터를 끄거나 KVM으로 전환하면 Windows가 가상 모니터를 주 모니터로 바꿀 수 있습니다. 이때는 확장할 화면이 없으므로 모니터를 다시 켜라는 안내가 나옵니다.

### 실행

Otter를 실행하고 Android 태블릿 한 대를 USB로 연결합니다.
태블릿에서 USB 디버깅을 허용하고 Otter를 열면 자동으로 연결됩니다.
호스트가 각 세션에 할당한 localhost ADB 포트만 사용하며 기존 Mac의 고정 포트와 충돌하지 않습니다.

WPF 빌드/게시 결과에 `SidecarRuntime`이 함께 있어야 합니다.

Windows 배포본은 코드 서명이 없어 Smart App Control이 켜진 Windows 11에서는 `Otter.exe`가 실행되지 않습니다
(애플리케이션 제어 정책 차단, #63, 미지원). 그런 PC에서 개발·검증할 때는 아래 "개발 중 공통 호스트 실행"처럼 Python 호스트를 직접 실행합니다(JSON 명령으로 제어).
확장 실기에는 [Virtual Display Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver) 26.12.3(SignPath Foundation 서명)을 썼습니다.
시스템 설정은 `ms-settings:display`로 열립니다.
UAC·로그인 등 보안 데스크톱과 더 높은 권한의 앱에 입력하는 것은 Windows 보안 정책에 따라 제한됩니다.

## Ubuntu 24.04 이상

배포 전 기본 연결은 **Ubuntu 26.04 GNOME Wayland** 실기에서 확인했습니다. Ubuntu 24.04 실기 설치·연결은 미확인입니다.
미러링, 오른쪽 확장, USB 재연결 결과는 [실기 기록](SIDECAR-TEST.md#2026-12-09-ubuntu-2604-배포-전-연결-확인)을 참고하세요.
이 호스트는 데스크톱 세션(GNOME Wayland·X11)용이며, 화면과 네트워크가 없는 헤드리스 리눅스 서버용 USB 콘솔은 별도 저장소([otter-cli](https://github.com/rokpolar/otter-cli))로 분리되어 있습니다.

개발 도구가 없는 시험 데스크톱에서는 빌드한 `.deb`만 복사해 설치할 수 있습니다.
26.04.1 GNOME VM에서 아래 한 번으로 런타임 의존성까지 설치했고 Version 1.0.0을 확인했습니다.

```bash
sudo apt install ./otter_1.0.0_all.deb
apt show otter
adb devices -l
```

USB 연결 시 ADB 목록에 USB 기기가 `device`로 나와야 합니다. 시험한 GDM 로그인 사용자는 기기 ACL로 접근했고
추가 udev 규칙이 필요하지 않았습니다. `no permissions`이면 해당 기기의 udev/활성 사용자 권한부터
확인해야 합니다. VM의 USB 패스스루는 호스트의 MTP 마운트와 충돌할 수 있으며 일반 USB 직결 조건과 다릅니다.

소스에서 빌드하는 경우:

```bash
sudo apt-get install adb iproute2 openssl gir1.2-secret-1 python3-qrcode python3-zeroconf python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 \
  gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 \
  gstreamer1.0-pipewire gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
  gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly gstreamer1.0-x libxtst6 x11-xserver-utils
meson setup linux/build linux
meson compile -C linux/build
sudo meson install -C linux/build
otter
```

### GNOME Wayland

GNOME Mutter의 ScreenCast·RemoteDesktop 세션과 PipeWire를 사용합니다.
확장은 RecordVirtual로 가상 모니터를 생성하고, 미러링은 기본 모니터를 캡처합니다.
캡처는 GStreamer의 pipewiresrc → x264enc → h264parse로 처리합니다.
터치는 같은 세션의 포인터 API로 해당 스트림 안에 매핑합니다.
시스템에서 공유를 종료하면 세션도 종료합니다.

**알려진 문제**

- 공유 중 화면을 잠그면 GNOME 세션이 끝날 수 있습니다. GNOME Shell이 SIGSEGV로 종료된 기록이 있으며 원인은 확인되지 않았습니다. 화면을 잠그기 전에 공유를 멈추세요.
- 기본 모니터 배율이 150%일 때 확장하면 공유 중에 100%로 바뀝니다. 공유를 끝내면 150%로 돌아옵니다.

일반적인 기본 모니터 한 대와 새 가상 모니터의 배치를 임시 적용합니다.
이미 여러 모니터를 복잡하게 배치한 환경의 자동 재배치는 지원하지 않으며 명확한 오류를 표시합니다.
Mutter의 D-Bus API는 버전 간 호환성이 보장되지 않는 내부 인터페이스입니다.
지원하지 않는 데스크톱이나 거절된 요청은 오류로 표시하고 미러링으로 몰래 전환하지 않습니다.

### X11

기본 모니터 미러링은 ximagesrc로 캡처하고 XTest로 포인터 입력을 전달합니다.
확장은 사용자가 미리 구성한 VIRTUAL 또는 DUMMY RandR 출력 한 대를 활성화해 사용합니다.
GPU 드라이버가 해당 가상 출력과 선택한 해상도를 제공해야 합니다.
앱이 Xorg 설정 파일·커널 모듈·물리 모니터 모드를 자동 변경하지는 않습니다.
가능하면 GNOME Wayland의 가상 모니터 기능을 사용하세요.

26.04 기본 GNOME 설치에는 Xorg 로그인 항목이 없어, 시험 VM에 `openbox`를 추가했습니다.
실제 Xorg 세션을 고른 뒤 `XDG_SESSION_TYPE=x11`인지 확인했습니다.
시험 VM의 `/etc/gdm3/custom.conf`는 `WaylandEnable=false`, `DefaultSession=openbox`였고,
AccountsService의 세션과 세션 종류도 `openbox`/`x11`로 지정했습니다.
시험용 자동 로그인 설정은 일반 설치에 필요한 조건이 아닙니다.

QEMU `virtio-vga,max_outputs=2`가 기본 `Virtual-1`과 추가 `Virtual-2`를 제공했으며
이 드라이버에서는 별도 Xorg 설정 파일이 필요하지 않았습니다. 다음 모드를 Virtual-2에 미리 추가했습니다.

```bash
xrandr --addmode Virtual-2 1920x1200
xrandr --newmode 1200x1920 154.0 1200 1248 1280 1360 1920 1923 1929 1960 +hsync -vsync
xrandr --addmode Virtual-2 1200x1920
```

이 시험은 Otter에서 고정 `1920×1200`을 선택했습니다. 기본 `fit1920`은 기기 비율을 따르므로
Galaxy A17처럼 다른 비율이면 `1920×886`/`886×1920` 등 그 기기에 맞는 모드가 따로 필요합니다.

오른쪽 확장 전에는 `Virtual-1 1280x800+0+0`, 추가 출력은 꺼진 상태였고,
확장 중에는 화면 전체 3200×1200과 `Virtual-2 1920x1200+1280+0`이 관찰됐습니다.
종료 뒤에는 원래 배치로 복원됐습니다. 이 virtio 시험 방법은 네이티브 AMD GPU에서 가상 출력을
만드는 방법을 검증한 것이 아닙니다. 가상 출력에 선택한 해상도가 없으면 재시도하지 않고
해당 모드를 추가하거나 다른 해상도를 고르라는 안내와 함께 일시 정지합니다(#88).

### 태블릿 카메라

연결된 태블릿의 카메라를 회의 앱에서 웹캠으로 고를 수 있습니다. **실제 PC와 태블릿에서는 아직 확인하지 않았습니다.**
Mac과 Windows 호스트는 지원하지 않으며, 그 호스트에 연결한 태블릿에는 카메라 항목이 나오지 않습니다.
Mac은 서명·공증된 카메라 확장이, Windows 11은 관리자 권한으로 등록하는 별도 구성 요소가 필요합니다.

1. Otter **설정 › 태블릿 카메라**에서 **태블릿 카메라 사용 준비**를 누르고 관리자 암호를 입력합니다. `v4l2loopback` 모듈을 불러와 `Otter Camera` 장치를 만듭니다. 다음 부팅부터는 다시 준비해야 하며, **다시 시작한 뒤에도 준비해 두기**를 켜면 부팅할 때마다 준비합니다.
2. 태블릿이 연결되어 있었다면 Otter가 한 번 다시 연결합니다. 호스트는 연결할 때 한 번만 카메라를 쓸 수 있는지 알리기 때문입니다.
3. 태블릿에서 뒤로 가기를 눌러 연결 조작 패널을 열고 **태블릿 카메라**에서 **전면**이나 **후면**을 고릅니다. 처음에는 카메라 권한을 묻습니다.
4. 태블릿 카메라를 **켠 뒤에** 회의 앱을 열거나 카메라 목록을 새로 고쳐 Otter 창에 나온 이름(보통 `Otter Camera`)을 고릅니다. 켜기 전에는 앱의 목록에 나오지 않을 수 있습니다.
5. 태블릿 화면 위의 **카메라 켜짐, 눌러서 끄기**를 누르면 바로 꺼집니다. 연결이 끊기거나, 연결 설정을 바꾸거나, Otter를 벗어나도 꺼지며 자동으로 다시 켜지지 않습니다.

| 상황 | 동작과 해결 |
| --- | --- |
| 이 커널에 모듈이 없음 | 커널에 맞는 `linux-modules-v4l2loopback-generic` 계열 패키지(HWE 커널은 이름에 `-hwe-`가 붙습니다)를 설치하고 다시 시작합니다. `v4l2loopback-dkms`는 Secure Boot에서 별도 키 등록이 필요하므로 쓰지 않습니다. Otter가 패키지를 설치하지는 않으며, 없어도 화면·입력은 그대로 동작합니다 |
| 커널이 모듈을 거부함 | 직접 빌드한 모듈은 Secure Boot에서 서명이 없으면 거부됩니다. Ubuntu 커널에 포함된 모듈을 씁니다. Otter는 Secure Boot 설정을 바꾸지 않습니다 |
| OBS 가상 카메라가 이미 있음 | 불러온 모듈을 내리거나 다시 설정하지 않습니다. `exclusive_caps`가 켜져 있고 비어 있는 장치면 함께 쓰고, OBS가 쓰는 중이면 카메라를 쓸 수 없다고 안내합니다 |
| 검은 화면 | Android 빠른 설정의 카메라 사용 차단을 끕니다. 차단 중에도 앱에는 오류 없이 검은 영상이 올 수 있습니다 |
| 태블릿이 뜨거움 | 15 fps로 낮추고, 더 뜨거워지면 카메라를 끄고 이유를 보여 줍니다 |
| 소리 | 카메라는 소리를 보내지 않습니다. 회의 앱에서 컴퓨터의 마이크를 고르거나 [태블릿 마이크](#태블릿-마이크)를 따로 켭니다 |

준비 도우미는 `/usr/libexec/otter/prepare-camera`이고 버튼을 누를 때만 `pkexec`로 실행합니다. `.deb` 설치 중에는 실행하지 않습니다.
다시 시작한 뒤에도 준비하는 설정은 `/etc/modules-load.d/otter-camera.conf`와 `/etc/modprobe.d/otter-camera.conf`에 저장하고, 스위치를 끄거나 `.deb`를 제거하면 지웁니다. 불러온 모듈은 다음 부팅까지 남습니다.
가상 카메라에 영상이 나오는 동안에는 같은 컴퓨터의 다른 프로그램도 읽을 수 있습니다([개인정보 안내](PRIVACY.md)).

태블릿 없이 가상 카메라만 확인하려면 아래를 실행합니다. 시험 영상을 5분 동안 내보내므로 그동안 회의 앱에서 `Otter Camera`를 골라 봅니다.

```bash
python3 scripts/bench/check_ubuntu_camera.py --report
python3 scripts/bench/check_ubuntu_camera.py --seconds 300
```

### 태블릿 마이크

연결된 태블릿의 마이크를 회의 앱에서 마이크로 고를 수 있습니다. **실제 PC와 태블릿에서는 아직 확인하지 않았습니다.**
Ubuntu 24.04와 26.04의 기본 소리 서버인 PipeWire로 만들기 때문에 준비 과정, 관리자 암호, 커널 모듈이 필요 없습니다.
Mac과 Windows 호스트는 지원하지 않으며, 그 호스트에 연결한 태블릿에는 마이크 항목이 나오지 않습니다.

1. Otter **설정 › 태블릿 마이크**에 준비됐다고 나오는지 확인합니다.
2. 태블릿에서 뒤로 가기를 눌러 연결 조작 패널을 열고 **태블릿 마이크**에서 **켜기**를 누릅니다. 처음에는 마이크 권한을 묻습니다. 카메라와 따로 켜며, 함께 써도 됩니다.
3. 회의 앱의 마이크 목록에서 `Otter Microphone`을 고릅니다. 이 장치는 태블릿 마이크가 켜져 있는 동안에만 있습니다.
4. 태블릿 화면 위의 **마이크 켜짐, 눌러서 끄기**를 누르면 바로 꺼집니다. 연결이 끊기거나, 연결 설정을 바꾸거나, Otter를 벗어나도 꺼지며 자동으로 다시 켜지지 않습니다.

| 상황 | 동작과 해결 |
| --- | --- |
| 상대방에게 소리가 울림 | 컴퓨터 스피커 소리가 태블릿 마이크로 들어갑니다. 컴퓨터에서 헤드폰을 쓰거나 회의 앱의 반향 제거를 켭니다 |
| 태블릿에 마이크 항목이 없음 | 설정 창의 안내를 확인합니다. PipeWire가 꺼져 있으면 `systemctl --user status pipewire wireplumber`로 상태를 보고 켠 뒤 태블릿을 다시 연결합니다. 호스트는 연결할 때 한 번만 마이크를 쓸 수 있는지 알립니다 |
| PulseAudio만 쓰는 시스템 | 지원하지 않습니다. 화면, 입력, 카메라는 그대로 동작합니다 |
| 켜자마자 꺼지거나 소리가 없음 | 태블릿의 다른 앱이 마이크를 쓰고 있거나 Android 빠른 설정에서 마이크가 차단되어 있습니다. 끈 이유가 태블릿에 나옵니다 |
| 껐다 켠 뒤 회의 앱에 소리가 없음 | 장치가 새로 만들어지므로 앱에 따라 `Otter Microphone`을 다시 골라야 합니다 |
| 소리가 늦음 | 끊김을 막으려고 약 40 ms를 모아 둡니다. Wi-Fi 상태가 나쁘면 오래된 소리를 버려서 지연이 쌓이지 않습니다 |

가상 마이크가 있는 동안에는 같은 컴퓨터의 다른 프로그램도 들을 수 있습니다([개인정보 안내](PRIVACY.md)).

태블릿 없이 가상 마이크만 확인하려면 아래를 실행합니다. 작은 시험음을 5분 동안 내보내므로 그동안 회의 앱에서 `Otter Microphone`을 골라 봅니다.
끝난 뒤에는 장치가 목록에서 사라져야 합니다.

```bash
python3 scripts/bench/check_ubuntu_mic.py --report
python3 scripts/bench/check_ubuntu_mic.py --seconds 300
```

## 설정과 실행 파일

Windows 설정은 `%APPDATA%/Otter/sidecar.json`, Ubuntu 설정은
`$XDG_CONFIG_HOME/otter/sidecar.json`(기본 `~/.config/otter/sidecar.json`)에 저장합니다.

선택적 환경변수:

- `OTTER_PYTHON`: Windows 호스트에서 실행할 Python 파일의 전체 경로.
- `OTTER_ADB`: ADB 실행 파일의 전체 경로.
- `OTTER_FFMPEG`: Windows FFmpeg 실행 파일의 전체 경로.
- `OTTER_CONFIG_DIR`: `sidecar.json`을 둘 폴더. Windows에서는 Wi-Fi 키와 등록 정보(`wifi.dpapi`, 기본 `%LOCALAPPDATA%/Otter`)도 여기에 둡니다. 테스트가 개발자의 실제 설정을 건드리지 않도록 씁니다.

개발 중 공통 호스트 실행:

```bash
python3 -m pip install -e ./sidecar_host
python3 -m otter_sidecar.cli
```

CLI는 stdin/stdout의 JSON 한 줄 메시지로 통신합니다.
`{"action":"start","options":{"mode":"mirror"}}`, `{"action":"pause"}`, `{"action":"quit"}`를 받으며
stdout에는 상태 이벤트만 내보냅니다. stdin이 닫혀도 캡처·입력을 정리합니다.
Windows 코드 페이지와 관계없이 stdin과 stdout은 UTF-8입니다.

Windows에서 태블릿 없이 전 구간을 확인하려면 앱을 게시한 뒤 아래를 실행합니다. 스크립트가 태블릿 역할을 하고 캡처·인코딩·입력·키 저장소·가상 디스플레이는 실제 것을 씁니다.
`wifi`는 작은 시험 창 안에서 마우스를 움직이고, `usb`는 화면 배치를 잠시 바꿨다가 되돌립니다. 실제 설정과 등록 정보는 건드리지 않습니다.

```powershell
dotnet publish windows/Otter/Otter.csproj -c Release -r win-x64 --self-contained true -o build/windows
python scripts/bench/check_windows_host.py wifi
python scripts/bench/check_windows_host.py usb
```

## 검증과 한계

프로토콜 파서, 손상된 패킷, Annex-B 경계, 설정 검증, 입력 좌표, 세션 재시작·취소는 자동 테스트로 확인합니다.
Ubuntu CI는 GStreamer 실제 테스트 패턴을 H.264로 인코딩해 패킷화하고 디코딩을 확인합니다.
Windows WPF는 Windows CI에서 빌드하고 런타임 Python 파일이 포함되는지 검사합니다.
Windows 호스트의 미러링·확장·입력·재연결은 2026-12 실기에서 확인했습니다([SIDECAR-TEST](SIDECAR-TEST.md)).
Windows Server 2025 CI(Smart App Control `Off`)에서는 배포 EXE의 영어 화면·설정 저장·진단 클립보드 복사를 확인했고,
같은 배포 DLL에서 문화권을 지정해 한국어 WPF 화면도 확인했습니다.
현재 Windows 실기 환경은 Windows 11 Home 25H2입니다. Windows 10, 개발 도구가 없는 새 PC에서의 설치,
WPF 앱과 실제 USB 태블릿을 함께 쓰는 연결·입력은 확인하지 않았습니다(2026-12-08 결정, 릴리스 노트에 명시).
Windows 11의 Smart App Control `On` 상태는 지원하지 않습니다. 코드 서명 없이 배포하기로 했습니다(2026-12-06, #63).
Ubuntu는 PR #88 빌드의 `.deb`를 26.04 GNOME Wayland 실제 PC에 설치해 미러링·오른쪽 확장·탭·USB 재연결을 확인했습니다(2026-12-09).
26.04.1 VM의 실제 Xorg/USB에서도 화면과 합성 탭을 확인했습니다.
Ubuntu 24.04, 실물 펜, 배율 150·200%의 입력 정밀도, 두 기기 동시 연결, 절전은 확인하지 않았습니다.
GNOME의 화면 잠금과 배율 150% 확장은 위 [알려진 문제](#gnome-wayland)를 참고하세요.

## 구현 근거

- [Microsoft Indirect Display Driver 개요](https://learn.microsoft.com/en-us/windows-hardware/drivers/display/indirect-display-driver-model-overview)
- [Windows ChangeDisplaySettingsEx](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-changedisplaysettingsexw)
- [GNOME Mutter ScreenCast 인터페이스](https://github.com/GNOME/mutter/blob/gnome-46/data/dbus-interfaces/org.gnome.Mutter.ScreenCast.xml)
- [GNOME Mutter RemoteDesktop 인터페이스](https://github.com/GNOME/mutter/blob/gnome-46/data/dbus-interfaces/org.gnome.Mutter.RemoteDesktop.xml)
- [GStreamer x264enc](https://gstreamer.freedesktop.org/documentation/x264/index.html)
- [FFmpeg gdigrab 입력](https://ffmpeg.org/ffmpeg-devices.html#gdigrab)
