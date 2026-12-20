"""User-facing text for the Windows/Ubuntu host and the Ubuntu app.

English source text is the key. Add a language by adding a catalog to CATALOGS.
"""

import locale
import os

KO = {
    "Wi-Fi sharing": "Wi-Fi 공유",
    "Use Wi-Fi for video": "Wi-Fi로 화면 연결",
    "Automatic interfaces": "인터페이스 자동 선택",
    "Enter these six digits on the tablet on the same network.": "같은 네트워크에 연결된 태블릿에 아래 여섯 자리를 입력하세요.",
    "Create pairing code": "페어링 코드 만들기",
    "Copy code": "코드 복사",
    "Cancel pairing": "페어링 취소",
    "Approve": "승인",
    "Decline": "거절",
    "Revoke": "등록 해제",
    "Disconnect tablet": "태블릿 연결 끊기",
    "Enable Wi-Fi for this tablet": "이 태블릿에 Wi-Fi 사용",
    "Wi-Fi is congested. Restart at 4 Mbps": "Wi-Fi가 혼잡합니다. 4 Mbps로 다시 시작",
    "Use a trusted LAN or hotspot. Choose Wi-Fi and Resume to stream. If blocked, check the firewall and the setup guide.": "신뢰하는 로컬 네트워크나 핫스팟을 사용하세요. Wi-Fi를 선택하고 다시 시작을 누르세요. 연결되지 않으면 방화벽과 설정 가이드를 확인하세요.",
    "Pairing request": "페어링 요청",
    "Waiting for a paired tablet over Wi-Fi…": "페어링한 태블릿의 Wi-Fi 연결을 기다리고 있어요…",
    "Wi-Fi stopped responding. Reconnecting…": "Wi-Fi 응답이 없어 다시 연결하고 있어요…",
    "Wi-Fi setup failed. Check the selected network, credential store and firewall.": "Wi-Fi 설정에 실패했어요. 선택한 네트워크, 자격 증명 저장소와 방화벽을 확인하세요.",
    "Choose a private LAN or hotspot interface.": "사설 네트워크나 핫스팟 인터페이스를 선택하세요.",
    "Discovery is unavailable. Use the address and check UDP port 27185.": "기기를 찾을 수 없어요. 주소를 사용하고 UDP 포트 27185를 확인하세요.",
    "USB pairing timed out. Reconnect the cable and try again.": "USB 페어링 시간이 초과됐어요. 케이블을 다시 연결하고 시도하세요.",
    "The tablet could not save Wi-Fi pairing.": "태블릿에 Wi-Fi 페어링 정보를 저장하지 못했어요.",
    "Keyring unavailable. Pairings last only until Otter exits.": "키링을 사용할 수 없어요. Otter를 종료하면 페어링 정보가 사라져요.",
    "1. Install the required packages": "1. 필요한 패키지 설치",
    "2. Connect the Android tablet": "2. Android 태블릿 연결",
    "3. Resume": "3. 다시 시작",
    "ADB · USB debugging": "ADB · USB 디버깅",
    "Above the computer": "컴퓨터 위쪽",
    "An X11 display and GStreamer ximagesrc are required. On Wayland, use GNOME.": "X11 화면과 GStreamer ximagesrc가 필요해요. Wayland는 GNOME에서 사용하세요.",
    "Another monitor is in the selected position. Choose another side.": "선택한 배치에 다른 모니터가 있어요. 다른 방향을 선택하세요.",
    "Applying display settings…": "화면 설정을 적용하고 있어요…",
    "Arrange multiple monitors in the system display settings, then share with Mirror.": "다중 모니터 배치는 시스템 디스플레이 설정에서 구성한 뒤 미러링으로 공유하세요.",
    "Below the computer": "컴퓨터 아래쪽",
    "Bitrate": "화질",
    "Changes close the current connection and reconnect.": "변경하면 이전 연결을 정리한 뒤 다시 연결합니다.",
    "Check the connection": "연결을 확인하세요",
    "Check the device name.": "기기 이름을 확인하세요.",
    "Check the input setting.": "입력 설정을 확인하세요.",
    "Check the path to the {name} executable.": "{name} 실행 파일 경로를 확인하세요.",
    "Check the settings": "설정을 확인하세요",
    "Check the virtual output's rotation and mode in the system display settings.": "가상 출력의 회전이나 모드를 시스템 디스플레이 설정에서 확인하세요.",
    "Choose Follow tablet, 30 or 60 fps for the frame rate.": "프레임은 태블릿 설정, 30 또는 60 fps를 선택하세요.",
    "Connect one tablet over USB, allow debugging, then open Otter's sidecar screen.": "USB로 태블릿 한 대를 연결하고 디버깅을 허용한 뒤 Otter의 사이드카 화면을 여세요.",
    "Connect the USB cable, turn on USB debugging on the tablet, then open Otter's sidecar screen.": "USB 케이블을 연결하고 태블릿에서 USB 디버깅을 켠 뒤 Otter의 사이드카 화면을 여세요.",
    "Connection": "연결 상태",
    "Connection method": "연결 방식",
    "Couldn't apply the virtual display position.": "가상 디스플레이 배치를 적용할 수 없어요.",
    "Couldn't connect to the GNOME session bus.": "GNOME의 사용자 세션 버스에 연결할 수 없어요.",
    "Couldn't find an X11 display to share.": "공유할 X11 디스플레이를 찾을 수 없어요.",
    "Couldn't find the main display to share.": "공유할 기본 디스플레이를 찾을 수 없어요.",
    "Couldn't identify the virtual monitor that was created.": "생성한 가상 모니터를 정확히 식별할 수 없어요.",
    "Couldn't open an X11 input session.": "X11 입력 세션을 열 수 없어요.",
    "Couldn't open display settings. Open them from System Settings.": "디스플레이 설정을 열 수 없어요. 시스템 설정에서 직접 여세요.",
    "Couldn't read the H.264 frame.": "H.264 프레임을 읽을 수 없어요.",
    "Couldn't read the H.264 setup data.": "H.264 초기화 정보를 읽을 수 없어요.",
    "Couldn't read the display settings.": "화면 설정을 읽을 수 없어요.",
    "Couldn't read the port ADB assigned.": "ADB의 USB 연결 포트를 읽을 수 없어요.",
    "Couldn't save the settings. They apply to this connection.": "설정을 저장할 수 없어요. 이번 연결에는 적용됩니다.",
    "Couldn't start GNOME Wayland screen sharing. Check for GNOME 42 or later and PipeWire. {detail}": "GNOME Wayland 화면 공유를 시작할 수 없어요. GNOME 42 이상과 PipeWire를 확인하세요. {detail}",
    "Couldn't start screen capture.": "화면 캡처를 시작할 수 없어요.",
    "Another app on the tablet is using Otter's connection. Close it, then open Otter's sidecar screen.": "태블릿의 다른 앱이 Otter 연결을 쓰고 있어요. 그 앱을 닫고 Otter의 사이드카 화면을 여세요.",
    "Didn't receive the tablet's connection settings.": "태블릿의 연결 설정을 받지 못했어요.",
    "Copy diagnostics": "진단 정보 복사",
    "Copied": "복사됨",
    "Copies the system version, settings and recent connection events to the clipboard. Nothing is sent.": "시스템 버전, 설정, 최근 연결 기록을 클립보드에 복사합니다. 어디로도 전송하지 않아요.",
    "Display": "디스플레이",
    "Encoder output exceeded the video packet limit.": "인코더 출력이 영상 패킷 한도를 넘었어요.",
    "Extend": "화면 확장",
    "Extend needs a signed virtual display driver and one virtual monitor. See the setup guide, then extend to it in Windows display settings.": "화면 확장에는 서명된 가상 디스플레이 드라이버와 가상 모니터 한 대가 필요해요. 설치 안내를 확인한 뒤 Windows 디스플레이 설정에서 확장으로 연결하세요.",
    "Extend on X11 needs one preconfigured VIRTUAL/DUMMY output. See the Ubuntu setup guide. GNOME Wayland creates the virtual monitor itself.": "X11 화면 확장에는 미리 구성한 VIRTUAL/DUMMY 출력 한 대가 필요해요. Ubuntu 설치 안내를 확인하세요. GNOME Wayland에서는 가상 모니터를 직접 만듭니다.",
    "Follow tablet": "태블릿 설정 따르기",
    "1920 long side (device ratio)": "긴 쪽 1920 (기기 비율)",
    "Frame rate": "프레임",
    "GNOME Wayland creates the extended screen itself. X11 needs a preconfigured VIRTUAL/DUMMY output.": "GNOME Wayland는 확장 화면을 직접 생성합니다. X11은 미리 구성한 VIRTUAL/DUMMY 출력이 필요합니다.",
    "GNOME couldn't prepare the shared stream.": "GNOME이 공유 스트림을 준비하지 못했어요.",
    "GNOME ended screen sharing.": "GNOME에서 화면 공유가 종료됐어요.",
    "GStreamer and Python GObject are required. See the Ubuntu setup guide.": "GStreamer와 Python GObject가 필요해요. Ubuntu 설치 안내를 확인하세요.",
    "GStreamer plugins are required: {plugins}": "GStreamer 플러그인이 필요해요: {plugins}",
    "How to connect a tablet": "태블릿 연결 방법과 설치 안내",
    "In Windows display settings, set the virtual monitor to “Extend these displays”.": "Windows 디스플레이 설정에서 가상 모니터를 ‘바탕 화면 확장’으로 활성화하세요.",
    "Invalid video packet size.": "올바르지 않은 영상 패킷 크기입니다.",
    "Left of the computer": "컴퓨터 왼쪽",
    "Matching display settings with the tablet…": "태블릿과 화면 설정을 맞추고 있어요…",
    "Mirror": "화면 미러링",
    "More than one Android device is connected. Connect only the tablet you want to use.": "Android 기기가 여러 대 연결됐어요. 사용할 태블릿 한 대만 USB로 연결하세요.",
    "No first frame arrived. Check the screen-sharing settings and PipeWire.": "첫 화면을 받지 못했어요. 화면 공유 설정과 PipeWire 상태를 확인하세요.",
    "On GNOME Wayland, a virtual monitor is created and removed when the connection ends.": "GNOME Wayland에서는 가상 모니터를 만들고 연결 종료 시 제거합니다.",
    "Open Otter's sidecar screen on the tablet.": "태블릿에서 Otter의 사이드카 화면을 여세요.",
    "Open display settings": "디스플레이 설정 열기",
    "Pause": "일시 정지",
    "Paused": "일시 정지됨",
    "Permissions and compatibility": "권한과 호환성",
    "Preparing screen capture and video…": "화면 캡처와 영상 전송을 준비하고 있어요…",
    "Preparing screen sharing": "화면 공유 준비 중",
    "Preparing the computer screen…": "컴퓨터 화면을 준비하고 있어요…",
    "Preparing the extended display…": "확장 디스플레이를 준비하고 있어요…",
    "Pressure and tilt are supported on Mac.": "필압·기울기는 Mac에서 지원합니다.",
    "Quality": "화면 품질",
    "Resolution": "해상도",
    "Resume": "다시 시작",
    "Resume to find your tablet automatically.": "다시 시작하면 태블릿을 자동으로 찾습니다.",
    "Right of the computer": "컴퓨터 오른쪽",
    "Run this on a Windows host.": "Windows 호스트에서 실행하세요.",
    "Screen capture ended. {detail}": "화면 캡처가 종료됐어요. {detail}",
    "Screen capture stopped. {detail}": "화면 캡처가 중단됐어요. {detail}",
    "Screen mode": "화면 모드",
    "Sharing screen": "화면 공유 중",
    "Shows the computer's main screen on the tablet.": "컴퓨터의 기본 화면을 태블릿에 표시합니다.",
    "Sidecar": "사이드카",
    "Tablet position": "태블릿 배치",
    "USB connections use ADB. Turn on USB debugging in the tablet's developer options.": "USB 연결에는 ADB를 사용합니다. 태블릿의 개발자 옵션에서 USB 디버깅을 켜 주세요.",
    "The .deb installs these for you. From source, run:": ".deb로 설치하면 함께 설치됩니다. 소스에서 실행할 때는 아래 명령을 실행하세요:",
    "The X11 output {output} has no {mode} mode. Add the mode as described in the Ubuntu setup guide, or choose another resolution.": "X11 출력 {output}에 {mode} 모드가 없어요. Ubuntu 설치 안내대로 모드를 추가하거나 다른 해상도를 선택하세요.",
    "The X11 virtual output isn't active.": "X11 가상 출력이 활성화되지 않았어요.",
    "The connection closed. Reconnecting.": "연결이 종료됐어요. 다시 연결합니다.",
    "The encoded frame is too large.": "인코더 프레임이 너무 큽니다.",
    "The input packet is incomplete.": "입력 패킷이 불완전합니다.",
    "The settings message is too large.": "설정 메시지가 너무 큽니다.",
    "The system ended screen sharing. Press Resume to ask again.": "시스템에서 화면 공유가 종료됐어요. 다시 시작을 눌러 재요청하세요.",
    "The system ended screen sharing. Press Resume to share again.": "시스템에서 화면 공유가 종료됐어요. 다시 공유하려면 다시 시작을 누르세요.",
    "The system's screen-sharing indicator stays on. Ended sharing, denied permissions and unsupported setups appear under Connection.": "시스템의 화면 공유 표시를 유지합니다. 공유 종료, 권한 거절, 지원하지 않는 환경은 연결 상태에 표시합니다.",
    "The tablet connection closed.": "태블릿 연결이 종료됐어요.",
    "The tablet resolution is out of range.": "태블릿 해상도가 지원 범위를 벗어났어요.",
    "The tablet took too long to respond.": "태블릿 응답 시간이 초과됐어요.",
    "The tablet's settings message is incomplete.": "태블릿 설정 메시지가 불완전합니다.",
    "The video packet is too large.": "영상 패킷이 너무 큽니다.",
    "The virtual display driver doesn't offer the selected resolution. Add the mode to the driver or pick another resolution under Quality.": "가상 디스플레이 드라이버에 선택한 해상도가 없어요. 드라이버에 모드를 추가하거나 화면 품질의 해상도를 바꾸세요.",
    "This tablet app's protocol version isn't supported.": "태블릿 앱의 프로토콜 버전을 지원하지 않아요.",
    "Timed out preparing the first frame. Check the capture settings.": "첫 화면 준비 시간이 초과됐어요. 영상 캡처 설정을 확인하세요.",
    "Timed out waiting for the GNOME display state.": "GNOME 화면 상태를 기다리는 시간이 초과됐어요.",
    "Touch input needs libX11 and libXtst. You can turn input off and share video only.": "터치 입력에 libX11·libXtst가 필요해요. 입력을 끄고 영상만 공유할 수도 있어요.",
    "Touch input stopped. Video sharing continues. {detail}": "터치 입력이 중지됐어요. 영상은 계속 공유합니다. {detail}",
    "USB connection": "USB 연결",
    "Unlock the tablet and allow USB debugging.": "태블릿 잠금을 풀고 USB 디버깅을 허용하세요.",
    "Unsupported bitrate.": "지원하지 않는 화질입니다.",
    "Unsupported connection command.": "지원하지 않는 연결 명령입니다.",
    "Unsupported connection type.": "지원하지 않는 연결 방식입니다.",
    "Unsupported input.": "지원하지 않는 입력입니다.",
    "Unsupported resolution.": "지원하지 않는 해상도입니다.",
    "Unsupported screen mode or position.": "지원하지 않는 화면 모드 또는 배치입니다.",
    "Use the tablet as a second screen or show the computer's main screen.": "태블릿을 두 번째 화면으로 쓰거나 컴퓨터의 기본 화면을 표시합니다.",
    "Use touch and pen as a pointer": "터치·펜을 포인터로 사용",
    "Video": "영상 정보",
    "Waiting for tablet": "태블릿 연결 대기 중",
    "Turn on Wi-Fi sharing and select an available local interface.": "Wi-Fi 공유를 켜고 사용할 수 있는 로컬 인터페이스를 선택하세요.",
    "Windows blocked the input. Apps running as administrator and secure screens can't be controlled.": "Windows가 입력을 허용하지 않았어요. 관리자 권한 앱과 보안 화면은 조작할 수 없어요.",
    "Windows doesn't support this virtual display mode.": "Windows가 가상 디스플레이 모드를 지원하지 않아요.",
    "gstreamer1.0-pipewire is required.": "gstreamer1.0-pipewire가 필요해요.",
    "{name} is required. See the setup guide.": "{name}가 필요해요. 설치 안내를 확인하세요.",
    "{width}×{height} · {fps} fps · {bitrate} Mbps": "{width}×{height} · {fps} fps 설정 · {bitrate} Mbps",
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
