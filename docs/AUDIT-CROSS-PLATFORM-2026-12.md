# 플랫폼 교차 감사 보고서 (2026-12-25)

대상: `main` e8a7df4(v1.3.1)의 USB 프로토콜 v1과 Wi-Fi(TLS 1.3, SPKI 핀, HMAC-SHA-256, 페어링·재연결, 하트비트).
범위: `android/`, `apple/`, `sidecar_host/`, `windows/`, `linux/`.
표기: **[재현]** 수정 전 코드에서 테스트로 실패를 확인, **[코드]** 코드로만 확인, **[제안]** 구현하지 않은 설계.

실제 태블릿, Windows, Ubuntu에서는 실행하지 않았습니다. 모든 수정은 프로토콜 바이트를 바꾸지 않습니다.

## 1. 요약

- Python·Swift·Kotlin의 패킷 파서와 Wi-Fi 계약 코덱에서는 동작 차이를 찾지 못했습니다. 비정상 입력 벡터를 62개 늘렸고 세 구현이 모두 통과합니다.
- 결함은 파서가 아니라 상태와 자원 관리에 있었습니다. 10건을 고쳤습니다.
- 고치지 않은 항목은 3절에 이유와 함께 적었습니다. 우선순위가 가장 높은 것은 R1(Mac의 네트워크 변경 처리)과 R2(Keystore 오류 시 신뢰 삭제)입니다.

## 2. 고친 결함

| # | 위치 | 문제 | 수정 | 근거 |
| --- | --- | --- | --- | --- |
| F1 | Android `WifiClient` | 저장된 컴퓨터와 다시 페어링하다 호스트가 저장하지 않은 것으로 끝나면, 되돌리기 전에 임시 기록이 지워져 **이전의 정상 페어링까지 사라짐** | 복구 확인이 임시 기록을 직접 지우지 않고, 이전 기록을 되돌림 | [재현] |
| F2 | Android `WifiClient`, `HostTrustStore` | 이전 연결 시도가 늦게 `revoked`를 받으면 핀만 보고 지워 **새 페어링을 삭제** | 핀과 `peer_id`가 모두 같은 기록만 삭제 | [재현] |
| F3 | Android `HostDiscovery` | mDNS 결과가 `discoverServices` 반환 전에 오거나 큐 확인 직후에 추가되면 처리되지 않고 남음 | 관리자 객체를 먼저 설정하고, 해제 뒤 큐를 다시 확인 | [코드] |
| F4 | macOS `InvitationBook` | 이미 페어링된 `peer_id`의 페어링 요청을 승인하면 저장된 비밀 키를 덮어씀. Python은 `rejected`로 거절 | 저장된 `peer_id`면 `rejected`. 비밀 키를 잠시 읽지 못해도 거절 | [코드], 회귀 테스트 추가 |
| F5 | macOS `WifiListener` | 거절한 연결도 주소별 횟수에 더해, 계속 재시도하는 태블릿이 **제한에서 벗어나지 못함** | 받아들인 연결만 셈 | [코드], 회귀 테스트 추가 |
| F6 | macOS `WifiListener` | 인증 전의 임의 `peer_id`와 지난 주소가 표에 계속 쌓임 | 조회는 저장하지 않고, 기록할 때 1분이 지난 항목을 모두 제거 | [코드], 회귀 테스트 추가 |
| F7 | macOS `WifiWriter` | 프레임을 버린 뒤 CONFIG를 다시 보낼 때마다 CAPS도 보냄. 규격은 첫 CONFIG 앞에 한 번 | 세션당 한 번. 반복을 기대하던 기존 테스트 1건도 규격과 Python 동작에 맞춤 | [코드] |
| F8 | Python `HostController` | Wi-Fi 상태 콜백에서 예외가 나면 **Wi-Fi 작업 스레드가 끝나고 돌아오지 않음** | 다른 상태 콜백처럼 예외를 막음 | [재현] |
| F9 | Python `WifiListener` | 연결용 스레드를 만들지 못하면(`RuntimeError`) 수신 루프가 끝남 | 해당 연결과 깨우기용 소켓 쌍만 닫고 계속 수신 | [재현] |
| F10 | Python `SocketStream` | TLS `close_notify` 없이 닫음. 규격은 `error` 뒤 `close_notify` 요구 | 보낼 데이터가 남지 않은 정상 종료에서 한 번 시도하고 기다리지 않음 | [재현] |

## 3. 고치지 않은 항목

| # | 내용 | 고치지 않은 이유와 권장 방향 |
| --- | --- | --- |
| R1 | macOS `SidecarController.checkInterfaces`는 제공 중인 인터페이스가 하나라도 바뀌면 공유를 껐다 켜, 관계없는 어댑터나 IPv6 주소 변경에도 **진행 중인 Wi-Fi 세션이 끊김**. Python은 사용 중인 주소가 남아 있으면 유지 | 잠자기·핫스팟 전환과 얽혀 실기 확인이 필요합니다. 활성 세션의 로컬 주소가 남아 있으면 리스너를 유지하고 탐색 광고만 갱신하는 방식을 권장합니다 |
| R2 | Android는 Keystore 복호화가 한 번 실패해도 `REVOKED`로 처리해 저장된 신뢰를 삭제 | 키가 영구 손상됐는지 일시 오류인지 구분하고 사용자 안내도 정해야 합니다. 일시 오류는 기록을 남기고 재시도하는 편이 안전합니다 |
| R3 | Android는 컴퓨터마다 기록이 하나라, 재페어링 요청을 보낸 뒤 앱이 종료되거나 연결이 끊기면 이전 기록이 임시 기록으로 바뀐 채 남음 | 커밋된 기록과 임시 기록을 함께 저장하도록 저장 형식을 확장해야 합니다 |
| R4 | macOS는 `session_ready` 직전에 먼저 온 바이트를 검사하지 않음. Python은 `protocol_error` | 인증은 이미 끝난 뒤라 우회 경로는 아닙니다. 스트림에 비차단 확인 기능이 필요합니다 |
| R5 | macOS는 연결 수 제한을 넘으면 말없이 닫고, Python은 실패 횟수 제한에서 `rate_limited`를 보냄 | TLS 전에 닫는 편이 비용이 적습니다. 태블릿은 둘 다 재시도합니다 |
| R6 | macOS는 저장 태블릿 수에 상한이 없고 Python은 64대 | 승인한 기기만 늘어나므로 위험은 낮습니다. 상한을 맞추려면 안내 문구가 필요합니다 |
| R7 | macOS는 승인 대기 중에도 탐색에 `pair=1`을 알리고 Python은 끔 | 탐색 정보는 힌트이고, 다른 태블릿은 `busy`를 받습니다 |
| R8 | macOS의 패킷 읽기는 화면 준비 뒤 시작해, 그동안 태블릿 PING에 답하지 못함 | 준비가 6초를 넘을 때만 문제입니다. 실측한 뒤 정합니다 |
| R9 | `aoa_usb.c`는 길이가 USB 최대 패킷 크기의 배수인 쓰기 뒤에 길이 0 패킷을 보내지 않음 | 태블릿 드라이버에 따라 전달이 늦어질 수 있으나 확인하지 못했습니다. 실기 계측이 먼저입니다 |
| R10 | Python 호스트에서 mDNS 이름이 겹치면 mDNS만 조용히 꺼짐 | UDP 탐색과 QR·코드 연결은 그대로 됩니다 |

`windows/`의 `HostBridge`·`HostSession`·`WifiVault`와 `linux/otter/session.py`는 코드로 검토했으며 고칠 결함을 찾지 못했습니다.

## 4. 테스트 확장

공유 벡터의 기존 항목은 모두 그대로이며 새 항목만 추가했습니다.

| 파일 | 추가 | 내용 |
| --- | --- | --- |
| `v1.json` | 27개 | `0xFFFFFFFF`와 최상위 비트만 켜진 길이, 정상 패킷 뒤의 악성 길이, 길이 필드 중간 종료, NAL 개수 65535, 빈 본문, fps·비트레이트 경계 |
| `wifi_v1.json` | 35개 | 깊은 JSON 중첩, 4000자리 정수, 2^64+1 버전, 잘린 객체·이스케이프, NUL 문자, 32비트를 넘는 포트, 개수 255, 잘못된 UTF-8 |

플랫폼 테스트는 19건을 추가했습니다(Python 9, Swift 7, Android 3). 잘못된 인증 프레임 길이, 증명 재전송, 메시지 도중 끊김, 같은 태블릿의 반복 재연결, 중복 페어링, 종료 알림을 다룹니다.

빈 스트림은 공유 벡터에 넣지 않았습니다. 빈 메모리 `InputStream`은 끝을 알리지 않아 Swift 테스트가 멈추기 때문입니다. 소켓이 닫히는 경우는 `ByteStreamTests`가 다룹니다.

### 실행 결과 (이 Mac, Swift 테스트는 2026-12-25, 나머지는 2026-12-28)

| 대상 | 결과 |
| --- | --- |
| Android `testDebugUnitTest` | 228건 중 224건 통과, 4건 건너뜀 |
| Swift(XCTest 대체 하네스) | 198건 통과, 2건 건너뜀(다른 프로세스가 필요한 상호 연동 테스트) |
| Python `unittest` | 305건 실행, 26건 건너뜀(GTK·GStreamer 등 필요). **테스트 5개에서 실패 7건** |
| ruff 검사·형식 | 통과 |

Python 실패 7건은 `127.0.0.2`를 쓰는 테스트 5개에서 나옵니다. macOS에는 이 주소가 기본으로 없으며, 수정 전 HEAD에서도 같은 7건이 실패합니다. 이 테스트들은 Ubuntu CI에서 확인해야 합니다.
이 Mac에는 Xcode와 pytest가 없어 `swift test`와 `pytest` 대신 위 방법을 썼습니다. Swift는 2026-12-28에 빌드만 다시 확인했습니다. Windows C#은 빌드하지 않았습니다.

## 5. 플랫폼 격차 해소 설계 [제안]

### 5.1 Linux AOA와 `otter-cli`의 충돌

`otter-cli`의 `packaging/udev/70-otter-cli.rules`를 확인한 결과 충돌 지점은 두 곳입니다.

1. **전환 경쟁.** Android 제조사 ID의 기기가 꽂히면 `otter-cli probe`가 곧바로 `OtterCLI`/`ServerConsole`로 전환합니다. Otter가 먼저 전환할 기회가 없습니다.
2. **전환 뒤 가로채기.** `18d1:2d00`·`2d01`이면 누가 전환했는지 보지 않고 `otter-cli@.service`를 시작합니다. Otter가 전환한 태블릿에도 root 권한의 콘솔 서비스가 붙어 인터페이스를 점유합니다.

1번은 Linux Otter가 ADB만 쓰는 지금도 USB 재연결을 일으킬 수 있습니다. 실기로는 확인하지 않았습니다.

**권장안: "내가 전환한 기기만 연다"를 양쪽 규칙으로 삼습니다.** USB ID는 같아도 물리 포트 경로(udev의 `%k`, 예: `1-4.2`)는 재연결 전후에 이어지므로 이것으로 구분합니다.

`otter-cli` 쪽(별도 저장소의 변경):

- `probe`는 `START`를 보내기 직전에 `/run/otter-cli/switched/<포트 경로>`를 만듭니다. root만 쓸 수 있습니다.
- 액세서리 규칙에 이 파일의 존재 조건을 추가합니다.

  ```udev
  ATTR{idVendor}=="18d1", ATTR{idProduct}=="2d00|2d01", TEST=="/run/otter-cli/switched/%k", TAG+="systemd", ...
  ```

- 액세서리가 아닌 기기가 같은 포트에 꽂히면 파일을 지워 오래된 표시가 남지 않게 합니다. 태그가 유지되어야 하므로 연결 중에는 지우지 않습니다.
- 앞선 규칙이 `ENV{OTTER_AOA_OWNER}=="otter"`를 설정했으면 `probe`를 실행하지 않습니다.

Otter 쪽(이 저장소):

- `.deb`에 `69-otter-aoa.rules`를 넣어 위 환경값과 `uaccess` 태그만 설정합니다. 프로그램은 실행하지 않습니다. `uaccess`는 `73-seat-late.rules`보다 앞에 있어야 적용됩니다.
- 둘 다 설치된 PC에서는 데스크톱용 Otter가 기본으로 우선합니다. `otter-cli`를 우선하려면 관리자가 `/etc/udev/rules.d/`에서 바꿉니다.
- 사용자가 연결을 시작할 때만 전환하고, 전환한 포트 경로와 시리얼을 `$XDG_RUNTIME_DIR/otter/aoa/`에 기록합니다. 기록과 맞는 액세서리만 엽니다.
- 인터페이스가 이미 점유돼 있으면 강제로 떼지 않고 "다른 프로그램이 태블릿을 사용 중입니다."라고 안내합니다.
- 연 뒤에는 macOS와 같은 제한 시간 안에 HELLO를 받아야 하며, 받지 못하면 놓습니다.

어느 한쪽만 새 버전이어도 안전해야 합니다. 구버전 `otter-cli`에는 표시 파일이 없으므로, Otter는 구버전 규칙이 설치돼 있으면 AOA를 끄고 ADB를 씁니다.

확인할 것: 허브·USB 2/3 전환 때 포트 경로가 유지되는지, `bind`·`change` 이벤트에서 조건이 유지되는지, 두 패키지의 설치·제거 순서. `otter-cli`의 `tests/virtual-tablet`을 확장해 자동화할 수 있습니다.

### 5.2 Windows AOA

- 사용자 프로그램에서 USB를 직접 다루려면 WinUSB가 연결돼야 합니다. AOA 기기가 Microsoft OS 디스크립터를 제공하지 않으면 INF와 서명된 카탈로그가 필요합니다([Microsoft 문서](https://learn.microsoft.com/en-us/windows-hardware/drivers/usbcon/winusb-installation)).
- 대상은 `18d1:2d00`과 `2d01`의 액세서리 인터페이스로 제한하고, ADB 인터페이스의 드라이버는 바꾸지 않습니다.
- **가장 큰 불확실성은 전환 전 단계입니다.** 전환 요청은 아직 MTP 드라이버가 잡은 원래 기기로 보내야 합니다. 제조사별 기기에 드라이버를 덮어씌우지 않고 보낼 방법이 있는지 먼저 시제품으로 확인하고, 없으면 Windows AOA는 보류합니다.
- 드라이버는 가상 디스플레이 드라이버처럼 설치 화면에서 명시적으로 동의받고, 제거할 때 함께 지웁니다. 서명 검사나 Smart App Control을 끄도록 안내하지 않습니다.

### 5.3 Windows 펜 필압

- `CreateSyntheticPointerDevice(PT_PEN, 1, …)`와 [`InjectSyntheticPointerInput`](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-injectsyntheticpointerinput)을 씁니다. Windows 10 1809 이상이 필요하고 드라이버는 필요 없습니다.
- TOUCH의 필압 0–65535를 [0–1024](https://learn.microsoft.com/en-us/windows/win32/api/winuser/ns-winuser-pointer_pen_info)로, 기울기 -127–127을 -90–90도로 바꿉니다. **프로토콜 변경은 없습니다.**
- HOVER는 범위 안, DOWN·MOVE는 접촉, UP은 접촉 해제로 옮깁니다. 연결이 끊기면 접촉과 범위를 모두 해제합니다.
- 생성에 실패하면 지금의 포인터 방식을 쓰고, CAPS 비트 2·3은 이번 세션에서 생성에 성공했을 때만 켭니다.
- 관리자 권한 창에는 입력할 수 없습니다. OS 정책이므로 우회하지 않습니다.

### 5.4 Ubuntu 펜 필압

- `uinput`으로 `ABS_PRESSURE`, `ABS_TILT_X/Y`, `BTN_TOOL_PEN`을 가진 가상 태블릿을 만듭니다. Wayland와 X11에서 같은 방법을 쓸 수 있습니다.
- `/dev/uinput`은 모든 입력을 흉내 낼 수 있는 강한 권한입니다. 카메라 준비처럼 설정에서 관리자 승인을 한 번 받고, 범위를 현재 로그인 사용자로 제한하며, 되돌리는 버튼을 둡니다.
- 가상 태블릿을 Otter가 만든 화면에 연결하는 방법이 핵심입니다. GNOME의 태블릿별 출력 설정이 가상 모니터에도 적용되는지 확인이 필요합니다. 연결하지 못하면 좌표가 어긋나므로 기능을 켜지 않습니다.
- 준비하지 않은 PC는 지금처럼 포인터로 동작하고 CAPS 비트를 켜지 않습니다.

### 5.5 권장 순서

1. Windows 펜: 드라이버와 프로토콜 변경이 없어 비용 대비 효과가 가장 큽니다.
2. `otter-cli`의 표시 파일과 규칙 변경: Linux AOA보다 먼저 배포해야 합니다.
3. Linux AOA.
4. Ubuntu 펜: 화면 연결 시제품이 성공하면 진행합니다.
5. Windows AOA: 전환 요청 시제품 결과를 보고 결정합니다.
