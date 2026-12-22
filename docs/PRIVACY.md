# Otter privacy notice / 개인정보 처리 안내

Last updated / 최종 수정: 2026-12-12

## English

Otter turns an Android tablet or phone into a USB or Wi-Fi display for a computer. It has no account, no cloud service and no
analytics, advertising or crash-reporting SDK.

**What Otter handles, and where it goes**

| Data | Where it goes | Kept |
| --- | --- | --- |
| The computer's screen image (video) | From the Otter host app on your computer to the Otter app on your tablet, over USB or local TLS 1.3 | Not stored. Each frame is decoded and shown, then discarded |
| Touch, pen and gesture input | From the tablet to the host app on your computer, over USB or local TLS 1.3 | Not stored |
| Settings (resolution, frame rate, quality, input mode, the last connection's feature summary) | Stay on the device where you set them | Until you uninstall the app or clear its data. Excluded from cloud backup and device transfer |
| Connection log (last 200 connection events) | Stays on the tablet, in memory only | Until the app closes. Shared only if you tap **Share diagnostics** and choose an app to send it with |

**Local Wi-Fi.** While sharing is on, the host listens locally and advertises its name, port, pairing availability and a public key hint. Nearby devices can see discovery traffic. Android uses network access for discovery and connections and the camera for optional QR scanning. Use six-digit pairing only on a trusted LAN. The tablet sends a proof derived from the digits. Keep the digits and two-minute invitation private. Copying it may leave it in clipboard history.

The host keeps its identity and tablet trust records in files only your account can read on macOS (`~/Library/Application Support/Otter/Wi-Fi`, not encrypted by Otter and left out of Time Machine), Windows user DPAPI storage or Ubuntu Secret Service. If the desktop keyring is unavailable Ubuntu shows a session-only warning. Android protects pairing secrets with Keystore. Revoke a tablet on the host to end access and forget the host on the tablet to remove its local copy. Turning off sharing stops listening and retains saved trust.

**Why the app has the INTERNET permission.** With USB debugging (ADB), the computer reaches the tablet through a
socket bound to `127.0.0.1` (loopback), which Android only allows with this permission. The socket refuses
connections from anywhere else, and Otter makes no connection to the internet. With the USB accessory mode (AOA) no
socket is used at all.

**Diagnostics you choose to share.** The report contains the app version, Android version, device model, screen
size, Otter's settings, the last connection's feature summary and recent connection events. It is handed to the
app you pick in the system share sheet; Otter does not send it anywhere itself.

**Children.** Otter does not knowingly collect any data from anyone, including children.

**Changes.** Changes to this notice are published in this file with a new date.

**Contact.** Open an issue on the project's GitHub repository.

## 한국어

Otter는 Android 태블릿이나 스마트폰을 컴퓨터의 USB 또는 Wi-Fi 보조 디스플레이로 쓰게 해 주는 앱입니다. 계정과 클라우드 서버가 없고,
분석·광고·충돌 보고 SDK를 넣지 않았습니다.

**Otter가 다루는 정보와 이동 경로**

| 정보 | 이동 경로 | 보관 |
| --- | --- | --- |
| 컴퓨터 화면 영상 | 컴퓨터의 Otter 호스트 앱 → 태블릿의 Otter 앱, USB 또는 로컬 TLS 1.3 연결 | 저장하지 않음. 프레임마다 디코딩해 표시한 뒤 버림 |
| 터치·펜·제스처 입력 | 태블릿 → 컴퓨터의 호스트 앱, USB 또는 로컬 TLS 1.3 연결 | 저장하지 않음 |
| 설정(해상도·프레임률·화질·입력 방식, 마지막 연결의 지원 기능 요약) | 설정한 기기 안에만 | 앱 삭제나 데이터 삭제 전까지. 클라우드 백업·기기 이전에서 제외 |
| 연결 기록(최근 연결 이벤트 200개) | 태블릿 메모리에만 | 앱이 종료될 때까지. **진단 정보 공유**를 누르고 보낼 앱을 직접 고른 경우에만 공유 |

**로컬 Wi-Fi.** 공유 중 호스트는 로컬 연결을 받고 이름·포트·페어링 가능 여부·공개 키 힌트를 알립니다. 같은 망의 기기가 탐색 정보를 볼 수 있습니다. Android는 탐색과 연결에 네트워크 권한을, 선택적 QR 스캔에 카메라를 씁니다. 여섯 자리 페어링은 신뢰하는 망에서만 쓰세요. 태블릿은 숫자에서 계산한 증명을 전송합니다. 여섯 자리 숫자와 2분짜리 초대는 비공개로 다루세요. 복사하면 클립보드 기록에 남을 수 있습니다.

호스트 키와 신뢰 정보는 macOS에서는 본인 계정만 읽을 수 있는 파일(`~/Library/Application Support/Otter/Wi-Fi`, Otter가 따로 암호화하지 않으며 Time Machine에서 제외), Windows 사용자별 DPAPI 저장소 또는 Ubuntu Secret Service에 보관합니다. Ubuntu에서 키 모음을 쓸 수 없으면 세션 한정 안내가 표시됩니다. Android는 Keystore로 비밀을 보호합니다. 호스트에서 태블릿 등록을 취소하면 접근이 중단됩니다. 태블릿의 사본은 호스트 삭제로 지웁니다. 공유를 끄면 수신이 중단되고 저장한 신뢰 정보는 유지됩니다.

**인터넷 권한이 있는 이유.** USB 디버깅(ADB) 연결에서 컴퓨터는 `127.0.0.1`(루프백)에 연 소켓으로 태블릿에
접속하는데, Android에서는 이 권한이 있어야 소켓을 열 수 있습니다. 이 소켓은 다른 곳에서 오는 연결을 거부하고,
Otter는 인터넷에 접속하지 않습니다. USB 액세서리 모드(AOA)에서는 소켓을 쓰지 않습니다.

**직접 공유하는 진단 정보.** 앱 버전, Android 버전, 기기 모델, 화면 크기, Otter 설정, 마지막 연결의 지원 기능 요약,
최근 연결 기록이 들어 있습니다. 시스템 공유 화면에서 사용자가 고른 앱으로 넘어가며, Otter가 직접 보내지 않습니다.

**아동.** Otter는 아동을 포함해 누구의 정보도 수집하지 않습니다.

**변경.** 이 안내가 바뀌면 이 파일에 새 날짜와 함께 게시합니다.

**문의.** 프로젝트 GitHub 저장소에 이슈를 남겨 주세요.
