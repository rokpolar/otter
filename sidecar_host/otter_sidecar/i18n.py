"""User-facing text for the Windows/Ubuntu host and the Ubuntu app.

English source text is the key. Add a language by adding a catalog to CATALOGS.
"""

import locale
import os

KO = {
    "1920 long side": "긴 쪽 1920",
    "2560 long side": "긴 쪽 2560",
    "Accept Wi-Fi connections": "Wi-Fi로 연결 받기",
    "Adds a virtual camera to this PC. Ubuntu asks for an administrator password.": "이 PC에 가상 카메라를 추가합니다. Ubuntu가 관리자 암호를 묻습니다.",
    "Allow": "허용",
    "An X11 display and GStreamer ximagesrc are required. On Wayland, use GNOME.": "X11 화면과 GStreamer ximagesrc가 필요합니다. Wayland는 GNOME에서 사용하십시오.",
    "Another app is using the virtual camera, or it was removed.": "다른 앱이 가상 카메라를 쓰고 있거나 가상 카메라가 사라졌습니다.",
    "Another app is using the virtual camera or set it up for itself. Close that app, then try again.": "다른 앱이 가상 카메라를 쓰고 있거나 다르게 설정했습니다. 그 앱을 닫고 다시 시도하십시오.",
    "Another app on the tablet is using Otter's connection. Close it, then open Otter.": "태블릿의 다른 앱이 Otter 연결을 쓰고 있습니다. 그 앱을 닫고 Otter를 여십시오.",
    "Another monitor is in the selected position. Choose another side.": "선택한 배치에 다른 모니터가 있습니다. 다른 방향을 선택하십시오.",
    "Applying display settings…": "화면 설정을 적용하고 있습니다…",
    "Arrange multiple monitors in the system display settings, then share with Mirror.": "모니터가 여러 대이면 확장할 수 없습니다. 미러링으로 바꾸십시오.",
    "Arrow keys move it. M turns mirroring on and off.": "방향키로 옮기고 M 키로 미러링을 켜고 끕니다.",
    "Automatic": "자동",
    "Balanced": "균형",
    "Bitrate": "비트레이트",
    "Cancel": "취소",
    "Check Wi-Fi on both devices.": "두 기기의 Wi-Fi를 확인하십시오.",
    "Check the cable.": "케이블을 확인하십시오.",
    "Check the connection": "연결을 확인하십시오",
    "Check the device name.": "기기 이름을 확인하십시오.",
    "Check the input setting.": "입력 설정을 확인하십시오.",
    "Check the path to the {name} executable.": "{name} 실행 파일 경로를 확인하십시오.",
    "Check the settings": "설정을 확인하십시오",
    "Check the virtual output's rotation and mode in the system display settings.": "가상 출력의 회전이나 모드를 시스템 디스플레이 설정에서 확인하십시오.",
    "Choose Follow tablet, 30 or 60 fps for the frame rate.": "프레임은 태블릿 설정, 30 또는 60 fps를 선택하십시오.",
    "Command to install packages": "패키지 설치 명령",
    "Connect from a saved tablet or create a code.": "저장된 태블릿에서 연결하거나 코드를 만드십시오.",
    "Connect “{name}”?": "‘{name}’ 연결을 허용하시겠습니까?",
    "Connected by cable": "케이블로 연결됨",
    "Connected now": "지금 연결됨",
    "Connection": "연결",
    "Connection method": "연결 방법",
    "Control the PC with touch and pen": "터치와 펜으로 PC 조작",
    "Copied": "복사했습니다",
    "Copies the system version, settings and recent connection events to the clipboard. Nothing is sent.": "시스템 버전, 설정, 최근 연결 기록을 클립보드에 복사합니다. 어디로도 전송하지 않습니다.",
    "Copy": "복사",
    "Copy diagnostics": "진단 정보 복사",
    "Couldn't apply the virtual display position.": "가상 디스플레이 배치를 적용할 수 없습니다.",
    "Couldn't connect to the GNOME session bus.": "GNOME의 사용자 세션 버스에 연결할 수 없습니다.",
    "Couldn't find an X11 display to share.": "공유할 X11 디스플레이를 찾을 수 없습니다.",
    "Couldn't find the main display to share.": "공유할 기본 디스플레이를 찾을 수 없습니다.",
    "Couldn't identify the virtual monitor that was created.": "생성한 가상 모니터를 정확히 식별할 수 없습니다.",
    "Couldn't open an X11 input session.": "X11 입력 세션을 열 수 없습니다.",
    "Couldn't open display settings. Open them from System Settings.": "디스플레이 설정을 열 수 없습니다. 시스템 설정에서 직접 여십시오.",
    "Couldn't prepare the camera. Try again.": "카메라를 준비하지 못했습니다. 다시 시도하십시오.",
    "Couldn't read the H.264 frame.": "H.264 프레임을 읽을 수 없습니다.",
    "Couldn't read the H.264 setup data.": "H.264 초기화 정보를 읽을 수 없습니다.",
    "Couldn't read the display settings.": "화면 설정을 읽을 수 없습니다.",
    "Couldn't read the port ADB assigned.": "ADB의 USB 연결 포트를 읽을 수 없습니다.",
    "Couldn't read the tablet camera's video.": "태블릿 카메라 영상을 읽을 수 없습니다.",
    "Couldn't save the settings. They apply to this connection.": "설정을 저장할 수 없습니다. 이번 연결에는 적용됩니다.",
    "Couldn't start GNOME Wayland screen sharing. Check for GNOME 42 or later and PipeWire. {detail}": "GNOME Wayland 화면 공유를 시작할 수 없습니다. GNOME 42 이상과 PipeWire를 확인하십시오. {detail}",
    "Couldn't start screen capture.": "화면 캡처를 시작할 수 없습니다.",
    "Create code": "코드 만들기",
    "Decline": "거절",
    "Diagnostics": "진단 정보",
    "Didn't receive the tablet's connection settings.": "태블릿의 연결 설정을 받지 못했습니다.",
    "Discovery is unavailable. Use the address and check UDP port 27185.": "기기를 찾을 수 없습니다. 주소를 사용하고 UDP 포트 27185를 확인하십시오.",
    "Display": "화면",
    "Encoder output exceeded the video packet limit.": "인코더 출력이 영상 패킷 한도를 넘었습니다.",
    "Enter these numbers on the tablet": "태블릿에 이 숫자를 입력하십시오",
    "Extend": "확장",
    "Extend needs a signed virtual display driver and one virtual monitor. See the setup guide, then extend to it in Windows display settings.": "화면 확장에는 서명된 가상 디스플레이 드라이버와 가상 모니터 한 대가 필요합니다. 설치 안내를 확인한 뒤 Windows 디스플레이 설정에서 확장으로 연결하십시오.",
    "Extend on X11 needs one preconfigured VIRTUAL/DUMMY output. See the Ubuntu setup guide. GNOME Wayland creates the virtual monitor itself.": "X11 화면 확장에는 미리 구성한 VIRTUAL/DUMMY 출력 한 대가 필요합니다. Ubuntu 설치 안내를 확인하십시오. GNOME Wayland에서는 가상 모니터를 직접 만듭니다.",
    "Fast writing": "빠른 필기",
    "Frame rate": "초당 프레임",
    "GNOME couldn't prepare the shared stream.": "GNOME이 공유 스트림을 준비하지 못했습니다.",
    "GNOME ended screen sharing.": "GNOME에서 화면 공유가 종료됐습니다.",
    "GStreamer and Python GObject are required. See the Ubuntu setup guide.": "GStreamer와 Python GObject가 필요합니다. Ubuntu 설치 안내를 확인하십시오.",
    "GStreamer has no H.264 decoder. Install the packages listed below.": "GStreamer에 H.264 디코더가 없습니다. 아래 패키지를 설치하십시오.",
    "GStreamer plugins are required: {plugins}": "GStreamer 플러그인이 필요합니다: {plugins}",
    "In Windows display settings, set the virtual monitor to “Extend these displays”.": "Windows 디스플레이 설정에서 가상 모니터를 ‘바탕 화면 확장’으로 활성화하십시오.",
    "Input and help": "입력과 도움",
    "Install Otter from the .deb to prepare the camera here.": "여기서 카메라를 준비하려면 .deb로 Otter를 설치하십시오.",
    "Install the pkexec package, then try again.": "pkexec 패키지를 설치하고 다시 시도하십시오.",
    "Invalid video packet size.": "올바르지 않은 영상 패킷 크기입니다.",
    "It will be able to see and control this PC.": "허용하면 PC 화면을 보고 조작할 수 있습니다.",
    "Keep it ready after a restart": "다시 시작한 뒤에도 준비해 두기",
    "Keyring unavailable. Pairings last only until Otter exits.": "키링을 사용할 수 없습니다. Otter를 종료하면 페어링 정보가 사라집니다.",
    "Lost the connection to the tablet": "태블릿과 연결이 끊겼습니다",
    "Lower quality": "화질 낮추기",
    "Match the tablet": "태블릿에 맞춤",
    "Matching display settings with the tablet…": "태블릿과 화면 설정을 맞추고 있습니다…",
    "Mirror": "미러링",
    "More than one Android device is connected. Connect only the tablet you want to use.": "Android 기기가 여러 대 연결됐습니다. 사용할 태블릿 한 대만 USB로 연결하십시오.",
    "Network": "네트워크",
    "No first frame arrived. Check the screen-sharing settings and PipeWire.": "첫 화면을 받지 못했습니다. 화면 공유 설정과 PipeWire 상태를 확인하십시오.",
    "No local network to use. Connect to Wi-Fi or Ethernet, or choose another network in Settings.": "쓸 수 있는 로컬 네트워크가 없습니다. Wi-Fi나 이더넷에 연결하거나 설정에서 다른 네트워크를 고르십시오.",
    "No picture arrived from the tablet camera.": "태블릿 카메라에서 영상이 오지 않았습니다.",
    "Open": "열기",
    "Open Otter on the tablet.": "태블릿에서 Otter를 여십시오.",
    "PC": "PC",
    "Pairing QR code": "페어링 QR 코드",
    "Pause": "일시 정지",
    "Paused": "잠시 멈췄습니다",
    "Plug in a USB-C cable or create a code.": "USB-C 케이블을 꽂거나 코드를 만드십시오.",
    "Prepare tablet camera": "태블릿 카메라 사용 준비",
    "Preparing screen capture and video…": "화면 캡처와 영상 전송을 준비하고 있습니다…",
    "Preparing the computer screen…": "컴퓨터 화면을 준비하고 있습니다…",
    "Preparing the extended display…": "확장 디스플레이를 준비하고 있습니다…",
    "Priority": "우선순위",
    "Ready. Turn the camera on from the tablet, then pick “{device}” in an app.": "준비됐습니다. 태블릿에서 카메라를 켠 뒤 앱에서 ‘{device}’를 고르십시오.",
    "Remove": "삭제",
    "Remove this tablet?": "이 태블릿을 삭제하시겠습니까?",
    "Remove {name}": "{name} 삭제",
    "Remove…": "삭제…",
    "Resolution": "해상도",
    "Resume": "다시 시작",
    "Run this on a Windows host.": "Windows 호스트에서 실행하십시오.",
    "Save for Wi-Fi": "Wi-Fi용으로 저장",
    "Saved tablets": "저장된 태블릿",
    "Screen capture ended. {detail}": "화면 캡처가 종료됐습니다. {detail}",
    "Screen capture stopped. {detail}": "화면 캡처가 중단됐습니다. {detail}",
    "Sending the screen to the tablet": "태블릿에 화면을 보내고 있습니다",
    "Settings": "설정",
    "Sharing screen": "화면 공유 중",
    "Sharp picture": "선명한 화면",
    "Starting the tablet camera…": "태블릿 카메라를 켜고 있습니다…",
    "Tablet camera off": "태블릿 카메라 꺼짐",
    "Tablet camera on: “{device}”, {width}×{height}, {fps} fps": "태블릿 카메라 켜짐: ‘{device}’, {width}×{height}, {fps} fps",
    "Tablet camera": "태블릿 카메라",
    "Tablet": "태블릿",
    "The .deb installs these for you.": ".deb로 설치했다면 이미 설치돼 있습니다.",
    "The X11 output {output} has no {mode} mode. Add the mode as described in the Ubuntu setup guide, or choose another resolution.": "X11 출력 {output}에 {mode} 모드가 없습니다. Ubuntu 설치 안내대로 모드를 추가하거나 다른 해상도를 선택하십시오.",
    "The X11 virtual output isn't active.": "X11 가상 출력이 활성화되지 않았습니다.",
    "The administrator password wasn't confirmed.": "관리자 암호를 확인하지 못했습니다.",
    "The connection closed. Reconnecting.": "연결이 종료됐습니다. 다시 연결합니다.",
    "The encoded frame is too large.": "인코더 프레임이 너무 큽니다.",
    "The input packet is incomplete.": "입력 패킷이 불완전합니다.",
    "The pen works as a mouse pointer. Pressure and tilt work on a Mac.": "펜은 마우스 포인터로 동작합니다. 필압과 기울기는 Mac에서 쓸 수 있습니다.",
    "The settings message is too large.": "설정 메시지가 너무 큽니다.",
    "The system ended screen sharing. Choose Try again to share again.": "시스템에서 화면 공유가 종료됐습니다. 다시 공유하려면 ‘다시 시도’를 누르십시오.",
    "The tablet asked for {asked}. For a sharper picture, raise the resolution on the tablet too.": "태블릿이 {asked} 해상도를 요청했습니다. 더 선명하게 보려면 태블릿에서도 해상도를 높이십시오.",
    "The tablet asked for {asked}. This setting reduces it to {used}.": "태블릿이 {asked} 해상도를 요청했습니다. 이 설정에 따라 {used} 해상도로 줄였습니다.",
    "The tablet camera stopped because the tablet is hot.": "태블릿이 뜨거워 카메라를 껐습니다.",
    "The tablet camera stopped. Another app on the tablet took it.": "태블릿 카메라가 꺼졌습니다. 태블릿의 다른 앱이 카메라를 쓰고 있습니다.",
    "The tablet camera stopped. {detail}": "태블릿 카메라가 꺼졌습니다. {detail}",
    "The tablet connection closed.": "태블릿 연결이 종료됐습니다.",
    "The tablet could not save Wi-Fi pairing.": "태블릿에 Wi-Fi 페어링 정보를 저장하지 못했습니다.",
    "The tablet is above the PC": "태블릿이 PC 위쪽에 있습니다",
    "The tablet is below the PC": "태블릿이 PC 아래쪽에 있습니다",
    "The tablet is to the left of the PC": "태블릿이 PC 왼쪽에 있습니다",
    "The tablet is to the right of the PC": "태블릿이 PC 오른쪽에 있습니다",
    "The tablet mirrors this PC": "태블릿이 PC와 같은 화면입니다",
    "The tablet resolution is out of range.": "태블릿 해상도가 지원 범위를 벗어났습니다.",
    "The tablet took too long to respond.": "태블릿 응답 시간이 초과됐습니다.",
    "The tablet's settings message is incomplete.": "태블릿 설정 메시지가 불완전합니다.",
    "The video packet is too large.": "영상 패킷이 너무 큽니다.",
    "The virtual camera stopped working.": "가상 카메라가 멈췄습니다.",
    "The virtual display driver doesn't offer the selected resolution. Add the mode to the driver or pick another resolution in Settings.": "가상 디스플레이 드라이버에 선택한 해상도가 없습니다. 드라이버에 모드를 추가하거나 설정에서 다른 해상도를 고르십시오.",
    "This PC's address": "이 PC의 주소",
    "This kernel has no v4l2loopback module. Install the linux-modules-v4l2loopback-generic package for your kernel and restart. See the Ubuntu setup guide.": "이 커널에 v4l2loopback 모듈이 없습니다. 커널에 맞는 linux-modules-v4l2loopback-generic 패키지를 설치하고 다시 시작하십시오. Ubuntu 설치 안내를 확인하십시오.",
    "This tablet app's protocol version isn't supported.": "태블릿 앱의 프로토콜 버전을 지원하지 않습니다.",
    "Timed out preparing the first frame. Check the capture settings.": "첫 화면 준비 시간이 초과됐습니다. 영상 캡처 설정을 확인하십시오.",
    "Timed out waiting for the GNOME display state.": "GNOME 화면 상태를 기다리는 시간이 초과됐습니다.",
    "To connect “{name}” again, you need a new code.": "‘{name}’ 기기를 다시 연결하려면 새 코드가 필요합니다.",
    "Touch input needs libX11 and libXtst. You can turn input off and share video only.": "터치 입력에 libX11과 libXtst가 필요합니다. 입력을 끄고 영상만 공유할 수도 있습니다.",
    "Touch input stopped. Video sharing continues. {detail}": "터치 입력이 중지됐습니다. 영상은 계속 공유합니다. {detail}",
    "Try again": "다시 시도",
    "Turn on Accept Wi-Fi connections in Settings and choose a network.": "설정에서 ‘Wi-Fi로 연결 받기’를 켜고 네트워크를 고르십시오.",
    "Turn on USB debugging on the tablet.": "태블릿에서 USB 디버깅을 켜십시오.",
    "USB cable": "USB 케이블",
    "USB cable (debugging)": "USB 케이블(디버깅)",
    "USB pairing timed out. Reconnect the cable and try again.": "USB 페어링 시간이 초과됐습니다. 케이블을 다시 연결하고 시도하십시오.",
    "Ubuntu display settings": "Ubuntu 디스플레이 설정",
    "Ubuntu refused the v4l2loopback module. Use the signed module from Ubuntu instead of a DKMS build. See the Ubuntu setup guide.": "Ubuntu가 v4l2loopback 모듈을 거부했습니다. DKMS로 빌드한 모듈 대신 Ubuntu가 서명한 모듈을 쓰십시오. Ubuntu 설치 안내를 확인하십시오.",
    "Unlock the tablet and allow USB debugging.": "태블릿 잠금을 풀고 USB 디버깅을 허용하십시오.",
    "Unsupported bitrate.": "지원하지 않는 화질입니다.",
    "Unsupported connection command.": "지원하지 않는 연결 명령입니다.",
    "Unsupported connection type.": "지원하지 않는 연결 방식입니다.",
    "Unsupported input.": "지원하지 않는 입력입니다.",
    "Unsupported resolution.": "지원하지 않는 해상도입니다.",
    "Unsupported screen mode or position.": "지원하지 않는 화면 모드 또는 배치입니다.",
    "Virtual camera": "가상 카메라",
    "Waiting for a tablet": "태블릿을 기다리고 있습니다",
    "Wi-Fi": "Wi-Fi",
    "Wi-Fi is slow": "Wi-Fi가 느려졌습니다",
    "Wi-Fi setup failed. Check the selected network, credential store and firewall.": "Wi-Fi 설정에 실패했습니다. 선택한 네트워크, 자격 증명 저장소와 방화벽을 확인하십시오.",
    "Wi-Fi stopped responding. Reconnecting…": "Wi-Fi 응답이 없어 다시 연결하고 있습니다…",
    "Windows blocked the input. Apps running as administrator and secure screens can't be controlled.": "Windows가 입력을 허용하지 않았습니다. 관리자 권한 앱과 보안 화면은 조작할 수 없습니다.",
    "Windows doesn't support this virtual display mode.": "Windows가 가상 디스플레이 모드를 지원하지 않습니다.",
    "gstreamer1.0-pipewire is required.": "gstreamer1.0-pipewire가 필요합니다.",
    "{minutes} min {seconds} sec left": "{minutes}분 {seconds}초 남음",
    "{name} is required. See the setup guide.": "{name}가 필요합니다. 설치 안내를 확인하십시오.",
    "{seconds} sec left": "{seconds}초 남음",
    "{width}×{height}, {fps} fps, {bitrate} Mbps": "{width}×{height}, {fps} fps 설정, {bitrate} Mbps",
}

CATALOGS = {"ko": KO}


def detect_language(environ=os.environ):
    """OTTER_LANG (set by the Windows app), then the POSIX locale variables, then the OS locale."""
    for name in ("OTTER_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        value = environ.get(name, "")
        if value and value not in ("C", "POSIX") and not value.startswith("C."):
            return value[:2].lower()
    system = (locale.getlocale()[0] or "").lower()
    return "ko" if system.startswith(("ko", "korean")) else "en"


class MessageCatalog:
    """Active translation dictionary looked up by English source strings."""

    def __init__(self, language: str):
        self._entries = CATALOGS.get(language, {})

    def set_language(self, language: str) -> None:
        self._entries = CATALOGS.get(language, {})

    def translate(self, text: str) -> str:
        return self._entries.get(text, text)


_active_catalog = MessageCatalog(detect_language())


def set_language(language: str) -> None:
    _active_catalog.set_language(language)


def _(text: str) -> str:
    return _active_catalog.translate(text)
