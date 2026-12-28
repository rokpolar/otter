# Otter USB 디스플레이 프로토콜 v1

Android 태블릿(`android/.../protocol/`)과 세 호스트(`apple/.../Protocol.swift`,
`sidecar_host/otter_sidecar/protocol/packets.py`)가 같은 바이트 형식을 사용합니다.
이 문서는 세 구현이 공통으로 지켜야 하는 계약입니다. 구현을 바꾸면 이 문서와 테스트를 함께 바꿉니다.
Wi-Fi 연결(계획)은 이 프로토콜 앞에 TLS와 인증 단계를 붙입니다. [WIFI-PROTOCOL.md](WIFI-PROTOCOL.md)를 보세요.

## 전송 계층

| 연결 방식 | 호스트 | 태블릿 쪽 엔드포인트 |
| --- | --- | --- |
| ADB | macOS, Windows, Ubuntu | `127.0.0.1:27183` TCP 서버(루프백 연결만 허용). 호스트는 `adb -s <serial> forward tcp:0 tcp:27183`으로 adb가 고른 빈 포트에 접속합니다. |
| AOA | macOS | USB Accessory 스트림. USB 디버깅이 필요 없습니다. |

### 수신 앱 확인

ADB 승인은 태블릿 기기를 믿는다는 뜻일 뿐, 27183 포트에서 응답하는 앱이 Otter라는 보장은 아닙니다.
그래서 ADB 호스트는 포워딩 전에 `adb shell "pm list packages -U com.rokpolar.otter; cat /proc/net/tcp /proc/net/tcp6"`를 실행합니다.
그리고 27183을 LISTEN 중인 모든 소켓의 uid가 설치된 Otter 앱의 uid인지 확인합니다.

| 결과 | 처리 |
| --- | --- |
| 모든 소켓이 Otter의 uid | 연결합니다. |
| 듣는 소켓이 없음 | 사이드카 화면을 열라고 안내하고 기다립니다. |
| 다른 앱의 uid가 하나라도 있음 | 포워딩하지 않고, 다른 앱이 연결을 쓰고 있다고 안내합니다. |

확인과 연결 사이에 Otter가 닫히고 다른 앱이 포트를 차지할 수 있습니다.
그래서 HELLO를 받은 뒤, CAPS·CONFIG를 보내거나 화면 캡처·입력을 시작하기 전에 같은 명령을 한 번 더 실행합니다.
이번에는 로컬 포트가 27183인 ESTABLISHED(상태 `01`) 소켓, 곧 이 연결을 수락한 쪽 소켓의 uid를 봅니다.
소켓 소유자는 커널이 기록하므로 다른 앱이 Otter의 uid를 흉내 낼 수 없습니다.
adbd가 연 반대쪽 소켓은 원격 포트가 27183이라 판정에 들어가지 않습니다.
모두 Otter의 uid가 아니면 연결을 닫고 같은 안내를 보여 줍니다.

판정 규칙은 `otter_sidecar/transport/adb.py`의 `receiver(listing, state)`와 `AdbTransport.receiver(_:state:)`가 같습니다.
AOA에서는 Android가 `accessory_filter.xml`이 맞고 사용자가 허락한 앱에만 액세서리를 넘깁니다.

AOA 식별 문자열 중 manufacturer·model·version(`SubMonitor`/`SubMonitor`/`1.0`)은
`android/app/src/main/res/xml/accessory_filter.xml`과 일치해야 하므로 바꾸지 않습니다.
설명은 `Otter USB Display`, URI는 빈 문자열입니다. 이 프로젝트가 관리하지 않는 주소를 넣지 않습니다.

별도 저장소로 분리된 [otter-cli](https://github.com/rokpolar/otter-cli)는 `OtterCLI`/`ServerConsole`/`1.0`을 쓰므로,
두 Android 앱을 같은 태블릿에 함께 설치해도 USB 액세서리를 연결할 때 Android가 자동 실행할 앱(인텐트 필터 대상)이 구분됩니다.
다만 Linux 호스트에서 나중에 AOA를 도입할 때는 전환된 기기의 USB ID(`18d1:2d00`·`2d01`)가 같아
`otter-cli`의 udev 규칙과 충돌할 수 있으므로, 호스트 측 구분 방법을 먼저 정해야 합니다.

## 패킷 형식

모든 정수는 little-endian입니다.

```
u32 length   // type 바이트 + body 길이, 1..4 MiB
u8  type
u8  body[length - 1]
```

| type | 이름 | 방향 | body |
| ---: | --- | --- | --- |
| 0x01 | HELLO | 태블릿 → 호스트 | `u16 version(=1) · u32 width · u32 height · u32 densityDpi · [u16 fps · u16 bitrateMbps]` |
| 0x02 | CONFIG | 호스트 → 태블릿 | `u16 spsLen · sps · u16 ppsLen · pps · [u32 width · u32 height · u16 fps]` (SPS/PPS는 시작 코드 없는 NAL) |
| 0x03 | FRAME | 호스트 → 태블릿 | `u64 ptsMicros · u8 keyframe · u16 nalCount · (u32 nalLen · nal)×nalCount` |
| 0x04 | TOUCH | 태블릿 → 호스트 | `u8 action(0 DOWN,1 MOVE,2 UP,3 HOVER) · u8 tool(0 손가락,1 펜,2 지우개) · u16 x · u16 y · u16 pressure · [i8 tiltX · i8 tiltY]` |
| 0x10 | CAPS | 호스트 → 태블릿 | `u16 version(=1) · u8 os(0 알 수 없음,1 macOS,2 Windows,3 Linux) · u32 flags` (선택 패킷, 아래) |
| 0x11 | GESTURE | 태블릿 → 호스트 | `u8 kind(0 스크롤,1 오른쪽 클릭) · u8 phase(0 시작,1 진행,2 끝,3 관성,4 관성 끝) · u16 x · u16 y · i16 dx · i16 dy` (선택 패킷, 아래) |
| 0x12–0x14 | PING · PONG · RECV_REPORT | Wi-Fi 세션 | 예약(선택 패킷). 형식은 [WIFI-PROTOCOL.md](WIFI-PROTOCOL.md#선택-제어-패킷0x120x17과-caps-bit-5) |
| 0x15–0x17 | WIFI_OFFER · WIFI_PROVISION · WIFI_PROVISION_RESULT | USB 세션 | 예약(선택 패킷). USB를 통한 Wi-Fi 페어링, 같은 문서 |
| 0x20 | CAMERA_START | 태블릿 → 호스트 | `u16 version(=1) · u8 streamId · u8 codec(0 H.264) · u8 facing(0 전면,1 후면,2 외장) · u8 fps · u16 width · u16 height · u16 spsLen · sps · u16 ppsLen · pps` (선택 패킷, [아래](#camera-태블릿-카메라)) |
| 0x21 | CAMERA_FRAME | 태블릿 → 호스트 | `u8 streamId · u8 flags(비트 0 IDR) · u64 ptsMicros · u16 nalCount · (u32 nalLen · nal)×nalCount` |
| 0x22 | CAMERA_STOP | 태블릿 → 호스트 | `u8 streamId · u8 reason(0 사용자,1 권한 없음,2 다른 앱이 사용,3 발열,4 오류)` |
| 0x23 | CAMERA_CONTROL | 호스트 → 태블릿 | `u8 streamId · u8 kind(0 ready,1 failed,2 request_idr,3 bitrate_cap_kbps) · u32 value` |
| 0x24 | MIC_START | 태블릿 → 호스트 | `u16 version(=1) · u8 streamId · u8 codec(0 PCM S16LE,1 Opus 예약) · u8 channels · u32 sampleRate · u16 frameSamples` (선택 패킷, [아래](#mic-태블릿-마이크)) |
| 0x25 | MIC_DATA | 태블릿 → 호스트 | `u8 streamId · u8 flags(비트 0 불연속) · u64 ptsMicros · payload` |
| 0x26 | MIC_STOP | 태블릿 → 호스트 | `u8 streamId · u8 reason(0 사용자,1 권한 없음,2 다른 앱이 사용,3 발열,4 오류)` |
| 0x27 | MIC_CONTROL | 호스트 → 태블릿 | `u8 streamId · u8 kind(0 ready,1 failed) · u32 value` |

대괄호 필드는 선택 필드입니다. 수신 측은 없으면 기본값(fps 60, 18 Mbps, 기울기 0)을 사용하고,
알 수 없는 추가 후행 바이트가 있어도 실패하지 않아야 합니다. FRAME은 예외로, 후행 바이트가 있으면 손상 패킷입니다.
CONFIG의 선택 필드 묶음(10바이트)은 전부 있거나 전부 없는 것으로 처리합니다. 10바이트보다 짧으면 무시합니다.

**값 범위**

| 필드 | 규칙 |
| --- | --- |
| 길이 | 1..4 MiB. 벗어나면 본문을 읽기 전에 거부합니다. |
| HELLO width·height | 태블릿 앱 창의 크기입니다. 전체 화면이면 화면 크기, 분할 화면·자유 창이면 그 창의 크기이고 세로로 들면 width < height입니다. 각각 1..8192. 벗어나면 거부합니다. 호스트는 해상도 설정을 적용한 뒤 비율을 지키며 인코더 범위에 맞춥니다(긴 쪽 최대 3840, 짧은 쪽 640–2400, 짝수). macOS와 Python 호스트가 같은 규칙을 씁니다. 긴 쪽 1920·2560 설정은 줄이기만 하고 키우지 않으므로, 실제 크기는 태블릿 요청과 호스트 설정 중 작은 쪽입니다. |
| HELLO fps·bitrate | 15..120 fps, 2..100 Mbps 밖이면 기본값(60, 18)을 씁니다. |
| TOUCH action·tool | action 0..3, tool 0..2 밖이면 거부합니다. |
| FRAME | NAL 개수 1 이상, 각 NAL 길이 1 이상. 본문을 넘거나 남으면 거부합니다. |

## CAPS (지원 기능)

호스트는 첫 CONFIG 바로 앞에 CAPS를 한 번 보냅니다. 이번 세션에서 실제로 되는 기능을 태블릿에 알려 주는 용도입니다.

| flags 비트 | 의미 |
| ---: | --- |
| 0 | 확장 화면(꺼져 있으면 미러링) |
| 1 | 터치·펜 입력을 컴퓨터에 전달 |
| 2 | 펜 필압이 앱까지 전달 |
| 3 | 펜 기울기가 앱까지 전달 |
| 4 | GESTURE를 처리함(손가락 스크롤·오른쪽 클릭) |
| 5 | USB를 통한 Wi-Fi 페어링을 지원함(예약. 아직 어느 호스트도 켜지 않음, [WIFI-PROTOCOL.md](WIFI-PROTOCOL.md)) |
| 6 | 태블릿 카메라를 받을 가상 카메라가 **지금 준비되어 있음**. Ubuntu만 켭니다 |
| 7 | 태블릿 마이크를 받을 가상 마이크를 **지금 만들 수 있음**. PipeWire가 실행 중인 Ubuntu만 켭니다 |

- 태블릿은 마지막 연결의 지원 범위를 홈 화면과 설정 화면에 표시합니다.
- 7바이트보다 짧거나 version이 1이 아니면 무시합니다. 알 수 없는 비트, 알 수 없는 os, 후행 바이트도 무시합니다.
- 태블릿은 CAPS를 먼저 보내지 않습니다. 2026-12-01 이전 macOS 호스트는 알 수 없는 패킷에서 세션을 끊기 때문입니다. 태블릿 쪽 응답은 호스트가 태블릿 기능을 알아야 할 때 추가합니다.
- CAPS를 모르는 구버전 태블릿은 이 패킷을 건너뛰고, 구버전 호스트는 CAPS를 보내지 않습니다. 어느 쪽이든 영상 연결은 그대로입니다.

## GESTURE (손가락 제스처)

CAPS에 비트 4가 있는 호스트에만 태블릿이 보냅니다. 그렇지 않으면 지금처럼 손가락을 마우스(TOUCH)로 보냅니다.

- 태블릿 판정: 탭은 TOUCH DOWN·UP(클릭), 끌기는 스크롤, 길게 누르기는 `kind 1`(오른쪽 클릭), 두 손가락은 태블릿 화면 확대·이동입니다.
- 펜 옆 버튼(S Pen 등)을 누른 채 펜을 대면 그 위치에서 `kind 1` 하나를 보내고, 펜을 뗄 때까지의 나머지 입력은 보내지 않습니다. GESTURE를 모르는 호스트에는 보통 펜 입력(TOUCH)을 보냅니다.
- `x`·`y`는 제스처를 시작한 위치(0..65535)입니다. `dx`·`dy`는 직전 이후의 손가락 이동을 영상 크기의 1/65535 단위로 나타냅니다. 양수는 오른쪽·아래이고, 화면 내용은 손가락을 따라갑니다.
- 스크롤은 `시작 → 진행… → 끝`이고, 튕기면 `관성… → 관성 끝`이 이어집니다. 관성은 태블릿이 계산합니다.
- 호스트 처리: macOS는 트랙패드와 같은 연속 스크롤(제스처·관성 단계 포함), Windows는 휠, X11은 휠 버튼, GNOME은 RemoteDesktop 축 이벤트입니다.
- 10바이트보다 짧거나, 모르는 kind·phase는 거부합니다. 후행 바이트는 무시합니다.

## CAMERA (태블릿 카메라)

CAPS에 비트 6이 있는 호스트에만 태블릿이 보냅니다. 카메라는 태블릿 사용자만 켤 수 있습니다.
**호스트가 카메라를 켜 달라고 요청하는 패킷은 없으며, 앞으로도 추가하지 않습니다.**

- 순서는 `START → FRAME… → STOP`입니다. 호스트는 가상 카메라에 첫 화면이 나온 뒤 `ready`를, 쓸 수 없으면 `failed`를 보냅니다. `failed`의 value는 0 알 수 없음, 1 잘못된 형식, 2 장치, 3 디코더입니다.
- `streamId`는 켤 때마다 1씩 늘고 255 다음은 0입니다. 전면·후면을 바꿀 때도 STOP 뒤에 새 streamId로 START를 보냅니다. 양쪽 모두 현재 streamId가 아닌 FRAME·STOP·CONTROL을 무시하고, 호스트는 새 START를 이전 스트림의 끝으로 봅니다.
- H.264 Baseline, B 프레임 없음, IDR 1초 간격입니다. SPS/PPS는 START에만 있고 시작 코드 없는 NAL입니다. 기본값은 1280×720, 30 fps, 3 Mbps입니다.
- 영상은 바로 선 방향이고 좌우 반전하지 않습니다. 태블릿을 세로로 들면 크기는 그대로 두고 좌우에 검은 여백을 넣습니다.
- `ptsMicros`는 태블릿 부팅 뒤 경과 시간(`elapsedRealtime`)입니다. 마이크도 같은 시계를 씁니다.

| 상한 | 값 |
| --- | --- |
| 크기 | 가로 1920, 세로 1080 이하, 0이 아닌 짝수 |
| fps | 1..30 |
| 패킷 | type을 포함해 512 KiB |

- 호스트는 상한을 넘거나 version·codec·facing·SPS·PPS가 잘못된 START를 거부하고, 후행 바이트가 있거나 IDR 비트가 NAL 종류와 다른 FRAME을 거부합니다. 예약 플래그 비트는 무시합니다. 모르는 STOP reason은 4로 봅니다. 태블릿은 모르는 CONTROL kind를 무시합니다.
- **카메라 오류는 화면 세션을 끊지 않습니다.** 그 스트림만 `failed`로 끝냅니다.
- 태블릿은 한 스레드에서 입력·제어 → 마이크 → 카메라 순서로 보냅니다. 카메라는 전송 중 1개, 대기 1개까지만 두고, 버린 뒤에는 다음 IDR부터 이어 갑니다. 입력 대기열 256개 한도에는 들어가지 않습니다. 이미 쓰고 있는 패킷은 중단할 수 없어서 패킷 상한을 512 KiB로 둡니다.
- 호스트는 입력을 읽는 스레드에서 디코딩하지 않고, 길이가 제한된 대기열과 별도 스레드를 씁니다. `request_idr`은 0.5초에 한 번까지 보냅니다. Wi-Fi가 혼잡하면 `bitrate_cap_kbps`로 카메라부터 낮춥니다.

## MIC (태블릿 마이크)

CAPS에 비트 7이 있는 호스트에만 태블릿이 보냅니다. 마이크는 태블릿 사용자만 켤 수 있고 카메라와 따로 켜고 끕니다.
**호스트가 마이크를 켜 달라고 요청하는 패킷은 없으며, 앞으로도 추가하지 않습니다.**

- 순서는 `START → DATA… → STOP`입니다. 호스트는 가상 마이크로 첫 소리를 내보낸 뒤 `ready`를, 쓸 수 없으면 `failed`를 보냅니다. `failed`의 value는 0 알 수 없음, 1 잘못된 형식, 2 장치입니다. START 뒤 5초 동안 DATA가 없으면 `failed`(0)입니다.
- `streamId`는 카메라와 같은 규칙을 따르지만 번호는 따로 셉니다. 양쪽 모두 현재 streamId가 아닌 DATA·STOP·CONTROL을 무시합니다.
- 태블릿은 48 kHz 모노 PCM을 20 ms(960샘플, 1920바이트)씩 보냅니다. payload는 채널이 번갈아 놓인 16비트 리틀 엔디언 정수입니다.
- `ptsMicros`는 카메라와 같은 시계(`elapsedRealtime`)입니다.
- 비트 0(불연속)은 이 패킷 앞의 소리가 빠졌다는 뜻입니다. 호스트는 이음매를 부드럽게 처리합니다.

| 상한 | 값 |
| --- | --- |
| 샘플레이트 | 8,000..48,000 Hz |
| 채널 | 1..2 |
| 패킷 길이 | 5..60 ms |
| payload | 16 KiB, 항상 `frameSamples × channels × 2`바이트 |

- 호스트는 version·codec이 다르거나 상한을 넘는 START와, payload 길이가 START와 맞지 않는 DATA를 거부합니다. 예약 플래그 비트는 무시합니다. 모르는 STOP reason은 4로 봅니다. 태블릿은 모르는 CONTROL kind를 무시합니다.
- **마이크 오류는 화면 세션도 카메라도 끊지 않습니다.** 그 스트림만 `failed`로 끝냅니다.
- 태블릿은 마이크를 최대 5개(100 ms)까지만 대기시키고, 넘치면 가장 오래된 것을 버린 뒤 다음에 보내는 패킷에 비트 0을 켭니다. 입력 대기열 256개 한도에는 들어가지 않습니다.
- 호스트는 입력을 읽는 스레드에서 소리를 처리하지 않고, 10개로 제한한 대기열과 별도 스레드를 씁니다. 약 40 ms를 모아 두고 재생하며, 태블릿과 PC의 시계 차이는 샘플을 조금씩 늘리거나 줄여 맞춥니다.

## 확장 규칙

1. **알 수 없는 type은 건너뜁니다.** 세 구현 모두 길이만큼 읽고 무시하며 세션을 끊지 않습니다.
   2026-12-01 이전 macOS 호스트는 알 수 없는 type에서 세션을 종료했습니다(이번 변경에서 수정).
   따라서 새 선택 패킷은 상대가 이 버전 이상임을 확인한 뒤에만 보내는 것이 안전합니다.
2. 기존 패킷의 의미나 필수 필드를 바꾸려면 HELLO `version`을 올립니다. 현재 구현은 버전 1만 수락합니다.
3. 새 기능은 선택 패킷으로 추가합니다. 0x10–0x3F는 세션 제어(능력 교환 CAPS 등)와 선택 스트림 용도로 예약합니다.
   현재 0x10–0x17(제어)과 0x20–0x27(태블릿이 보내는 카메라·마이크)을 할당했고 0x18–0x1F와 0x28–0x3F는 비어 있습니다.
4. 선택 패킷 처리에 실패해도 영상 세션을 끊지 않습니다.

## 공통 테스트 벡터

`protocol/vectors/v1.json`이 위 규칙의 기계 판독 버전입니다. 세 구현이 같은 파일을 읽습니다.

| 구현 | 확인하는 것 | 테스트 |
| --- | --- | --- |
| Python 호스트(Ubuntu·Windows) | 패킷 경계, HELLO·TOUCH·GESTURE·CAMERA·MIC 파싱, CONFIG·FRAME·CAPS·CAMERA_CONTROL·MIC_CONTROL 직렬화 | `sidecar_host/tests/test_vectors.py` |
| macOS 호스트 | 패킷 경계, HELLO·TOUCH·GESTURE 파싱, CONFIG·FRAME·CAPS 직렬화, CAMERA·MIC 건너뛰기 | `ProtocolVectorsTests`(CI에서 실행) |
| Android | 패킷 경계, CONFIG·FRAME·CAPS·CAMERA_CONTROL·MIC_CONTROL 파싱, HELLO·GESTURE·CAMERA·MIC 직렬화 | `ProtocolVectorsTest` |

`"canonical": true` 항목은 보내는 쪽이 정확히 그 바이트를 만들어야 합니다. 받는 쪽만 있는 항목은 파싱 결과만 확인합니다.
Wi-Fi 계약의 벡터는 `protocol/vectors/wifi_v1.json`(`generate_wifi.py`)에 따로 있습니다.
규칙을 바꾸면 `protocol/vectors/generate.py`를 고치고 `python3 protocol/vectors/generate.py`로 파일을 다시 만든 뒤,
세 구현의 테스트를 함께 통과시킵니다.

## 검증 범위

| 항목 | 테스트 |
| --- | --- |
| HELLO 골든 바이트, CONFIG 배치, 조각난 소켓 읽기 | `sidecar_host/tests/test_protocol.py` |
| 알 수 없는 type을 무시하고 TOUCH 계속 처리 | `test_session.py`(Python), `ProtocolTest.readerKeepsStreamAlignedAcrossUnknownPacketTypes`(Android), `ProtocolCancellationTests.testUnknownPacketTypeIsSkipped`(macOS, CI에서 실행) |
| FRAME 손상 패킷 거부 | `ProtocolTest`(Android) |
| 읽기 취소 | `ProtocolCancellationTests`(macOS) |
| 카메라가 입력을 막거나 세션을 끊지 않음, 다음 IDR까지 버리기, streamId | `UplinkWriterTest`·`CameraControllerTest`(Android), `test_camera.py`(Python) |
| 마이크가 입력·카메라를 막거나 세션을 끊지 않음, 오래된 소리 버리기, 불연속 표시, streamId | `UplinkWriterTest`·`MicControllerTest`(Android), `test_mic.py`(Python) |
| 소리 모으기, 시계 차이, 끊긴 곳의 이음매 | `test_playout.py`(Python) |
| 실제 PipeWire 가상 마이크: 앱마다 다른 지연 요청, 사라짐, PipeWire 종료 | `test_pipewire.py`(CI의 헤드리스 GNOME 단계에서 실행) |

