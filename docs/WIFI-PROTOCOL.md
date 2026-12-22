# Otter Wi-Fi 네트워크 계약 v1

USB 프로토콜([PROTOCOL.md](PROTOCOL.md)) 앞에 붙는 Wi-Fi 연결 단계의 바이트 계약입니다.
Android 태블릿, macOS 호스트, Python 호스트(Windows·Ubuntu)가 같은 규칙을 따릅니다.

**상태(2026-12-12, W5):** macOS 호스트와 Android 태블릿은 Wi-Fi로 페어링하고 연결합니다(W2).
W3에서 QR 페어링, USB 보조 페어링(CAPS bit 5, 0x15–0x17), mDNS(`_otter._tcp`)와 OTDC UDP 탐색,
사용자가 누를 때만 하는 `/24` 검색, `#<마지막 옥텟>` 입력, 자동 연결을 붙였습니다. W4에서 PING·PONG·RECV_REPORT
(0x12–0x14), 혼잡 시 화질 낮추기, 네트워크 변경 및 절전 복구를 추가했습니다. Python 호스트(Windows·Ubuntu)의 세션 연결과 WPF·GTK 4 제어는 W5에서 구현했습니다. 코덱 위치는 다음과 같습니다.

| 구현 | 코덱 | 테스트 |
| --- | --- | --- |
| Python | `sidecar_host/otter_sidecar/network/contract.py` | `test_wifi_vectors.py`, `test_wifi_tls_spike.py` |
| macOS | `apple/.../Sources/SidecarHost/Wifi/WifiContract.swift` | `WifiVectorsTests`, `WifiTLSSpikeTests`(CI에서 실행) |
| Android | `android/.../sidecar/wifi/WifiContract.kt`, `SpkiPinTrustManager.kt` | `WifiVectorsTest`, `WifiPinningTest` |

계약을 바꾸면 이 문서, `protocol/vectors/generate_wifi.py`, 세 구현의 테스트를 함께 바꿉니다.

## 상수

| 이름 | 값 |
| --- | --- |
| 네트워크 버전 | `1` |
| TCP 포트 | 기본 `27184`. 사용 중이면 빈 포트를 쓰고, 초대·발견·USB 프로비저닝에 실제 포트를 넣습니다. |
| UDP 발견 | 그룹 `224.0.0.184`(IANA 미할당 `224.0.0.151–250` 구간, LocalSend의 `.167`과 겹치지 않음), 포트 `27185` |
| mDNS 서비스 | `_otter._tcp` |
| 인증 메시지 최대 크기 | 16384바이트(16 KiB) |
| 초대 JSON 최대 크기 | 1024바이트 |
| 초대 기본 유효 시간 | 120초. 태블릿은 시계 차이로 300초까지 더 받아 줍니다. |
| 발견 데이터그램 최대 크기 | 512바이트 |
| 증명 도메인 구분자 | ASCII `otter-wifi-proof-v1` + `0x00`(20바이트) |

모든 정수는 little-endian입니다(USB 프로토콜과 같음).

## 연결 순서

```
태블릿                                  호스트
TCP 연결 ───────────────────────────────▶ (선택한 사설망 인터페이스에서만 수신)
TLS 1.3 핸드셰이크. 저장된 핀 또는 초대 핀 검증, 최초 숫자 페어링은 아래 규칙 적용
프리페이스 8바이트 ◀────────────────────▶ 프리페이스 8바이트   (양쪽이 동시에 보냄)
pair_request ──────────▶                  (QR·문자열 초대)
또는 pin_pair_start ───▶                  (숫자 페어링)
                 ◀────────── challenge
pin_pair_request ──────▶                  (숫자 페어링만)
                 ◀────────── pair_pending → (사용자 승인) → pair_accepted 또는 error
connect_request ───────▶
                 ◀────────── challenge
proof ─────────────────▶
                 ◀────────── session_ready 또는 error
HELLO(USB v1) ─────────▶  이후 CAPS·CONFIG·FRAME·TOUCH·GESTURE는 USB 프로토콜과 같음
```

`session_ready` 전에 미디어 패킷이 오면 인증 메시지로 해석되다 실패하므로 연결을 닫습니다.
`session_ready` 뒤에는 USB 프로토콜 v1을 그대로 씁니다(4 MiB 제한, 알 수 없는 type 건너뛰기).

## TLS와 인증서 정책

| 항목 | 규칙 |
| --- | --- |
| 버전 | TLS 1.3만. 1.2 이하로 내려가지 않습니다. |
| 0-RTT | 쓰지 않습니다. 호스트는 세션 티켓을 발급하지 않고(Python `num_tickets = 0`), 재개된 연결도 매번 앱 수준 인증을 다시 합니다. |
| 서버 인증 | QR·문자열 초대와 재연결에서 태블릿은 리프 인증서 DER의 SubjectPublicKeyInfo에 대한 SHA-256 하나(핀)만 신뢰합니다. 체인, 발급자, 이름, 유효 기간, 확장은 보지 않습니다. 핀이 다르면 핸드셰이크가 실패하므로 토큰이나 자격 증명이 전송되지 않습니다. |
| 클라이언트 인증서 | 쓰지 않습니다. Python `ssl`은 CA 없이 클라이언트 인증서를 요청할 수 없어 HMAC 증명을 씁니다. |
| SNI·ALPN | 보내지 않습니다. 대신 프리페이스의 magic이 프로토콜을 구분합니다. |
| 호스트 키 | 설치마다 ECDSA P-256 키 하나. 첫 Wi-Fi 활성화 때 만들고 내보내지 않습니다. 바이너리에 공용 키를 넣지 않습니다. |
| 인증서 | 자체 서명 X.509 v3, 주체·발급자 `CN=Otter Host`, 16바이트 양수 난수 일련번호, `ecdsa-with-SHA256`, `notBefore` = 생성 1일 전, `notAfter` = 10년 뒤(UTCTime). 확장은 필요 없습니다. |
| 갱신 | 같은 키로 언제든 다시 발급할 수 있습니다. 핀이 그대로라 재페어링이 필요 없습니다. 호스트는 시작할 때 만료까지 365일 미만이면 다시 발급합니다. |
| 키 교체 | 신원 초기화나 키 저장소 손실로 키가 바뀌면 핀이 달라집니다. 저장된 모든 태블릿이 연결을 거부하고 명시적인 재페어링을 요구합니다. 저장된 핀을 자동으로 바꾸지 않습니다. |

## 프리페이스(8바이트)

TLS 핸드셰이크가 끝나면 양쪽이 기다리지 않고 바로 보냅니다.

```
u8[4] magic = "OTWF" (4F 54 57 46)
u16   version = 1
u16   features   // bit 0 HEARTBEAT(PING/PONG), bit 1 RECV_REPORT, 나머지는 0으로 보내고 무시
```

- 협상된 기능은 두 프리페이스 `features`의 교집합입니다. 협상된 선택 패킷만 보냅니다.
- magic이 다르면 Otter가 아니므로 아무것도 보내지 않고 닫습니다(`not_otter`).
- version이 1이 아니면 호스트는 자기 프리페이스 뒤에 `error`(`incompatible_version`)를 v1 형식으로 보내고 닫습니다.
  태블릿은 업데이트 안내를 보여 줍니다. 앞으로의 버전도 magic·version 위치와 v1 `error` 메시지 형식을 유지합니다.

## 인증 메시지

### 프레이밍

```
u32 length   // 1..16384. 벗어나면 본문을 읽기 전에 protocol_error로 닫음
u8  json[length]
```

### JSON 부분집합

받는 쪽은 아래를 모두 지켜야 받아들입니다.

1. 올바른 UTF-8(overlong·서로게이트 인코딩 금지), BOM 없음.
2. 최상위는 객체 하나. 앞뒤 공백(스페이스, 탭, LF, CR) 말고는 다른 바이트가 없습니다.
3. 값은 문자열, 정수, `true`/`false`, 문자열 배열만 됩니다. `null`, 소수, 지수, 음수, 중첩 객체, 중첩 배열은 거부합니다.
4. 정수는 `0` 또는 `[1-9][0-9]*`이고 2^53−1 이하입니다.
5. 문자열 이스케이프는 JSON 표준을 따릅니다. `\u` 서로게이트는 짝이 맞아야 하고, 이스케이프되지 않은 제어 문자는 안 됩니다.
6. **키가 겹치면 거부합니다.** 비교는 이스케이프를 푼 뒤에 합니다(`"type"`과 `"type"`은 같은 키).
7. `v`(정수 1)와 `type`(문자열)이 꼭 있어야 하고, 스키마에 없는 필드가 있거나 필수 필드가 빠지면 거부합니다.

보내는 쪽은 정규형을 씁니다. 키를 사전순으로 정렬하고 공백 없이, 비 ASCII는 UTF-8 그대로 씁니다.
`"`와 `\`만 이스케이프하며 `/`는 이스케이프하지 않습니다.
정규형은 테스트 재현성을 위한 것이고, 받는 쪽은 공백·키 순서가 달라도 받아들입니다.

### 필드 형식

| 형식 | 규칙 |
| --- | --- |
| `id16` | 정규 base64url(RFC 4648 §5, 패딩 없음, 남는 비트 0)로 정확히 16바이트 = 22자 |
| `key32` | 같은 규칙으로 정확히 32바이트 = 43자 |
| `label` | UTF-8 1–64바이트, U+0000–U+001F·U+007F–U+009F 금지 |
| `code` | 아래 오류 코드 중 하나 |

### 메시지

| type | 방향 | 필드 |
| --- | --- | --- |
| `pin_pair_start` | 태블릿 → 호스트 | `peer_id: id16` |
| `pin_pair_request` | 태블릿 → 호스트 | `label: label`, `mac: key32`, `peer_id: id16`, `secret: key32` |
| `pair_request` | 태블릿 → 호스트 | `invitation_id: id16`, `token: key32`, `peer_id: id16`, `secret: key32`, `label: label`(태블릿 이름) |
| `pair_pending` | 호스트 → 태블릿 | 없음. 초대를 이 요청에 예약했고 사용자 승인을 기다립니다. |
| `pair_accepted` | 호스트 → 태블릿 | 없음. 자격 증명을 영구 저장한 **뒤에만** 보냅니다. |
| `connect_request` | 태블릿 → 호스트 | `peer_id: id16` |
| `challenge` | 호스트 → 태블릿 | `session_id: id16`, `nonce: key32`(둘 다 CSPRNG, 연결마다 새로 만듦) |
| `proof` | 태블릿 → 호스트 | `mac: key32` |
| `session_ready` | 호스트 → 태블릿 | 없음 |
| `error` | 양쪽(주로 호스트) | `code: code`, 선택 `retry_after_ms: 0..600000` |

예: `{"peer_id":"EBESExQVFhcYGRobHB0eHw","type":"connect_request","v":1}`

### 같은 네트워크의 여섯 자리 페어링

호스트는 120초짜리 초대를 만들 때마다 기존 QR·`otter-pair:` 토큰과 별개로 CSPRNG로 0–999999 중 하나를 균등하게 뽑습니다. 앞의 0도 포함한 ASCII 여섯 자리입니다. 화면에서는 `004 291`처럼 표시합니다. 로컬 UI 전용 IPC 필드는 `wifi.pin_code`입니다. 탐색 패킷, 네트워크 메시지, QR, 로그, 진단에는 숫자를 넣지 않습니다. OTWF 기능 비트나 기존 초대 형식은 바뀌지 않습니다. 구버전에는 QR·문자열 또는 USB를 사용합니다.

1. 태블릿은 선택한 컴퓨터에 TLS 1.3으로 접속해 리프 SPKI의 SHA-256을 관찰합니다. OTDC·mDNS에서 받은 `hostHint`가 있으면 앞 8바이트가 다를 때 핸드셰이크에서 바로 거부합니다. 수동 주소로 힌트 없이 시작할 수도 있습니다. 재시도부터는 최초 관찰한 전체 32바이트 핀을 검증합니다.
2. 프리페이스 뒤 `pin_pair_start`를 보내면 호스트는 사용 가능한 초대와 예약자를 확인합니다. 닫혔으면 `expired_invitation`, 다른 기기에 예약됐으면 `busy`를 보냅니다. 열려 있으면 해당 초대에 한정된 새 `challenge`를 발급합니다. 시작만으로 예약되지 않습니다.
3. 태블릿은 새 자격 증명을 보류 상태로 저장하고 같은 연결에서 같은 `peer_id`로 `pin_pair_request`를 보냅니다. 아래 식은 디코딩한 원본 바이트를 이어 붙입니다. 도메인 끝에는 NUL 하나가 들어갑니다.

```
salt = ASCII("otter-wifi-pin-v1") || 0x00 || u16_le(1)
       || spki_sha256[32] || peer_id[16] || session_id[16] || nonce[32]
mac  = PBKDF2-HMAC-SHA256(ASCII(code), salt[116], iterations=100000, dklen=32)
```

4. 호스트는 자신의 SPKI 해시로 계산해 상수 시간 비교를 합니다. 불일치마다 초대별 실패 횟수를 올리고 `invalid_token`을 반환합니다. 다섯 번째면 즉시 QR·문자열을 포함한 초대 전체를 취소합니다. 이전 초대의 응답은 새 초대에 영향을 주지 않습니다.
5. 성공하면 QR과 같은 원자적 예약, `pair_pending`, 사용자 승인, 저장, `pair_accepted` 순서입니다. 같은 ID와 secret의 재시도만 같은 예약을 사용합니다. 응답을 잃으면 보류 자격 증명으로 복구합니다. 재연결에는 별도의 새 challenge와 기존 HMAC을 씁니다.

**보안 한계.** 관찰한 SPKI와 실제 호스트 키가 다르면 증명을 그대로 중계해도 실제 호스트에서 실패합니다. 최초 숫자 페어링에서 탐색 힌트는 인증된 정보가 아니며 호스트는 숫자를 안다는 별도 증명을 보내지 않습니다. 악성 호스트가 자기 힌트를 광고하고 거짓 승인을 보내거나 받은 증명으로 숫자를 오프라인에서 추측할 수 있습니다. 다섯 번 제한은 실제 호스트의 온라인 검증에 적용됩니다. 신뢰하는 LAN에서만 사용하고 호스트 신원 확인이 필요하면 컴퓨터 화면의 QR이나 USB로 등록하세요.

### 오류 코드

`error`를 보낸 쪽은 TLS close_notify 뒤 연결을 닫습니다. 받은 쪽은 어떤 `error`도 세션 종료로 처리합니다.

| code | 뜻 | 태블릿 동작 |
| --- | --- | --- |
| `busy` | 이미 다른 태블릿이 화면을 쓰고 있거나, 초대가 다른 요청에 예약됨 | 알리고 `retry_after_ms`가 있으면 그 뒤 재시도 |
| `incompatible_version` | 네트워크 버전이 다름 | 업데이트 안내, 재시도 안 함 |
| `revoked` | 모르는 `peer_id`이거나 철회됨. 페어링이 커밋되지 않은 경우도 포함 | 저장된 신뢰 삭제, 재페어링 안내 |
| `invalid_token` | 초대 토큰 또는 숫자 증명 불일치 | 자동 재시도 안 함 |
| `expired_invitation` | 모르거나 만료·소비된 초대 | 새 초대 안내 |
| `invalid_proof` | HMAC 불일치 | 자동 재시도 중단, 재페어링 안내 |
| `protocol_error` | 형식·상태 위반 | 재시도 안 함 |
| `rate_limited` | 대기 중 핸드셰이크나 실패 횟수 한도 초과 | `retry_after_ms` 뒤 재시도 |
| `rejected` | 사용자가 거절했거나 승인 시간이 지남 | 알림 |

### 상태 머신(호스트)

| 상태 | 받을 수 있는 것 | 처리 | 제한 시간 |
| --- | --- | --- | --- |
| 프리페이스 대기 | 8바이트 | 위 규칙 | TLS 후 10초 |
| 숫자 증명 대기 | `pin_pair_request` | 시작 때와 ID가 다르면 `protocol_error`. 초대 교체·만료 시 `expired_invitation` | 10초 |
| 첫 메시지 대기 | `pin_pair_start`, `pair_request`, `connect_request` | 그 밖은 `protocol_error` | 10초 |
| 승인 대기 | 없음(태블릿이 보내면 `protocol_error`) | 초대 ID가 없거나 만료·소비 → `expired_invitation`, 토큰 불일치(상수 시간 비교) → `invalid_token`, 다른 `peer_id`가 예약 중 → `busy`, 같은 `peer_id`·`secret` 재요청 → 다시 `pair_pending`. 승인 → 저장 → `pair_accepted`. 거절·시간 초과 → `rejected` | 초대 만료까지(최대 120초) |
| 페어링 후 | `connect_request` | 같은 연결에서 바로 재연결 인증으로 넘어감 | 10초 |
| 증명 대기 | `proof` | 상수 시간 비교. 실패 → `invalid_proof`. 성공하면 철회·공유 상태를 다시 확인하고, 화면 슬롯이 차 있으면 `busy`, 아니면 슬롯을 잡고 `session_ready` | 10초 |

- 챌린지는 이 연결에서 한 번만 씁니다. 같은 `proof`를 다른 연결에서 다시 보내면 nonce가 달라 실패합니다.
- 권장 한도(선로 형식 아님): 대기 중 핸드셰이크 전체 8개·주소당 2개, `peer_id`당 증명 실패 분당 5회, 주소당 분당 20회.
- 태블릿은 예상하지 않은 메시지를 받으면 닫습니다. 응답 전에 연결이 끊긴 페어링은 보류 자격 증명으로 `connect_request`를 시도해
  성공하면 저장을 확정하고 `revoked`면 버립니다.

## 재연결 증명(HMAC-SHA-256)

```
key        = secret (32바이트, pair_request, pin_pair_request 또는 USB 프로비저닝에서 정한 값)
transcript = "otter-wifi-proof-v1" 0x00   (20바이트)
             u16 version = 1               (01 00)
             pin         (32바이트, 호스트 SPKI SHA-256)
             peer_id     (16바이트)
             session_id  (16바이트, challenge)
             nonce       (32바이트, challenge)
mac        = HMAC-SHA-256(key, transcript)   // 118바이트 입력, 모두 고정 길이라 구분자 불필요
```

핀을 넣었으므로 이 증명은 그 호스트 신원에만 유효합니다. 검증은 상수 시간 비교로 합니다
(Python `hmac.compare_digest`, Swift `HMAC.isValidAuthenticationCode`, Kotlin `MessageDigest.isEqual`).

## `otter-pair` 초대 문자열

```
otter-pair:<base64url(정규 JSON), 패딩 없음>
```

| 필드 | 형식 |
| --- | --- |
| `v` | 정수 1 |
| `type` | `"invitation"` |
| `id` | `id16`. 초대 ID |
| `token` | `key32`. 한 번 쓰는 토큰 |
| `pin` | `key32`. 호스트 SPKI 핀 |
| `endpoints` | 문자열 1–8개. 아래 엔드포인트 문법 |
| `exp` | 정수. 만료 Unix 초(호스트 시계) |
| `label` | `label`. 호스트 이름 |

- 파싱 전에 앞뒤 ASCII 공백(스페이스, 탭, CR, LF)만 잘라 냅니다. 접두사는 소문자 그대로 일치해야 합니다.
- 디코딩한 JSON은 1024바이트 이하이고 위 JSON 부분집합 규칙을 따릅니다. 필드가 더 있거나 빠지면 거부합니다.
- 태블릿은 `now > exp + 300`이면 `expired_invitation`으로 거부합니다. 만료와 한 번 사용 여부는 호스트가 최종 판단합니다.
- 초대 문자열과 QR은 로그에 남기지 않고, 소비되거나 만료되면 화면에서 지웁니다.

**엔드포인트 문법:** IPv4는 `a.b.c.d:port`이고 각 옥텟은 0–255, 앞자리 0은 안 됩니다.
IPv6는 `[addr]:port`이고 addr은 16진 그룹 1–4자리, `::`는 한 번만, 존 ID(`%`)와 점 표기 IPv4 포함 형식은 안 됩니다.
port는 1–65535, 앞자리 0은 안 됩니다. 호스트 이름은 받지 않습니다. 최대 47자입니다. 호스트는 IPv6를 RFC 5952 형식으로 보냅니다.

## UDP 발견

발견 결과는 힌트일 뿐입니다. 재연결에는 저장된 TLS 핀 전체를 검증합니다.

```
u8[4] magic = "OTDC"
u8    version = 1
u8    kind      // 1 PROBE(태블릿 → 224.0.0.184:27185), 2 ANNOUNCE(호스트 → 그룹), 3 REPLY(호스트 → PROBE 출발지로 유니캐스트)
u8    flags     // ANNOUNCE·REPLY의 bit 0 = 페어링 초대가 열려 있음. 나머지 무시
u8    reserved  // 0으로 보내고 무시
u8[8] requestId // PROBE: 난수, REPLY: PROBE 값 복사, ANNOUNCE: 0
-- ANNOUNCE·REPLY만 --
u16   tcpPort   // 1..65535
u8[8] hostHint  // 호스트 핀의 앞 8바이트
u8    labelLength (1..64) · label(UTF-8, label 규칙)
```

- 16바이트보다 짧거나 512바이트보다 크거나, magic·version·kind가 맞지 않거나, 필드가 잘못된 데이터그램은 조용히 버립니다. 뒤에 붙은 바이트는 무시합니다.
- 태블릿은 후보 주소로 **데이터그램 출발지 IP**와 `tcpPort`를 씁니다. 페이로드에 IP를 넣지 않아 NAT·다중 인터페이스 혼동을 피합니다.
- 태블릿은 임시 포트 소켓에서 PROBE를 0·1·3초에 보내고(TTL 1) 같은 소켓으로 REPLY를 받습니다. ANNOUNCE를 들으려면 Android `MulticastLock`이 필요합니다.
- 호스트는 공유를 켤 때와 인터페이스가 바뀔 때 ANNOUNCE를 0·1·3초에 보내고, 주소별로 REPLY 빈도를 제한합니다.
- v1 UDP 발견은 IPv4 전용입니다. IPv6 전용 LAN은 mDNS, 마지막 주소, 수동 입력을 씁니다.
- mDNS: 인스턴스 이름은 호스트 label, 포트는 TCP 포트, TXT는 `v=1`, `pair=0|1`, `hint=<hostHint 16자리 소문자 hex>`만 넣습니다.
  태블릿 정보·자격 증명·플랫폼 목록은 어떤 발견 경로에도 넣지 않습니다.

## 선택 제어 패킷(0x12–0x17)과 CAPS bit 5

USB 프로토콜의 예약 구간 `0x10–0x3F`에 할당합니다. `0x10 CAPS`, `0x11 GESTURE`와 겹치지 않습니다.
`0x18–0x1F`와 `0x28–0x3F`는 비워 둡니다. `0x20–0x27`은 [태블릿 카메라·마이크](PROTOCOL.md#camera-태블릿-카메라)가 씁니다(UDP로 옮길 때의 IDR 요청·참조 무효화 등).

| type | 이름 | 방향 | 조건 | body |
| ---: | --- | --- | --- | --- |
| 0x12 | PING | 양쪽 | Wi-Fi, HEARTBEAT 협상 | `u32 seq · u64 sendTimeMicros`(보낸 쪽 단조 시계) |
| 0x13 | PONG | 양쪽 | Wi-Fi, HEARTBEAT 협상 | 받은 PING 본문 앞 12바이트를 그대로 |
| 0x14 | RECV_REPORT | 태블릿 → 호스트 | Wi-Fi, RECV_REPORT 협상 | `u64 lastPtsMicros · u32 framesReceived · u32 framesDecoded · u32 bytesReceived · u16 decoderBacklog · u16 intervalMillis`(카운터는 세션 누적, 2^32에서 순환) |
| 0x15 | WIFI_OFFER | 태블릿 → 호스트 | USB, CAPS bit 5를 받은 뒤 한 번 | `u16 version(=1) · u8 len · label`(태블릿 이름) |
| 0x16 | WIFI_PROVISION | 호스트 → 태블릿 | USB, WIFI_OFFER 뒤 사용자 동작이 있을 때 | `u16 version(=1) · u8[32] pin · u8[16] peerId · u8[32] secret · u8 len · label(호스트) · u8 count(1..8) · (u8 len · endpoint ASCII)×count` |
| 0x17 | WIFI_PROVISION_RESULT | 태블릿 → 호스트 | WIFI_PROVISION에 대한 응답 | `u16 version(=1) · u8[16] peerId · u8 status`(0 저장함, 1 거절, 2 저장소 사용 불가) |

- 받는 쪽은 길이가 모자라거나 version·status·label·endpoint가 잘못된 본문을 **무시**합니다(세션은 유지). 뒤에 붙은 바이트는 무시합니다.
- 협상되지 않은 세션이나 조건에 맞지 않는 전송(예: Wi-Fi 세션의 0x15–0x17)도 무시합니다.

macOS·Android·Python 호스트는 협상된 기능에 따라 2초마다 PING을 보내고 Android는 같은 주기로 RECV_REPORT를 보냅니다.
보낸 seq와 sendTimeMicros가 일치하는 PONG으로 RTT를 계산합니다. 6초 동안 유효한 응답이 없거나
쓰기가 2초 동안 진행되지 않으면 연결을 닫습니다. 재연결하면 HELLO부터 다시 시작합니다.
호스트는 전송 중인 프레임과 대기 중인 프레임을 각각 최대 한 개(각 4 MiB)만 유지합니다.
인코딩한 프레임을 버렸다면 다음 IDR 앞에 CONFIG를 다시 보내고 그 전까지 종속 프레임을 보내지 않습니다.
혼잡이 지속되어도 사용자가 화질 낮추기를 선택할 때만 설정을 바꾸고 다시 연결합니다.

**CAPS bit 5(`0x20`)는 USB를 통한 Wi-Fi 페어링을 지원한다는 뜻입니다.** 호스트는 USB 세션에서만 이 비트를 켭니다.

1. 태블릿은 bit 5를 보면 WIFI_OFFER를 한 번 보냅니다. 구버전 호스트는 bit 5를 보내지 않으므로 태블릿도 보내지 않습니다.
2. 호스트는 Wi-Fi 공유가 켜져 있고 사용자가 **이 태블릿에 Wi-Fi 사용**을 눌렀거나 **USB 태블릿 자동 Wi-Fi 페어링**을 켜 두었을 때만
   새 `peerId`·`secret`을 만들어 보류 상태로 두고 WIFI_PROVISION을 보냅니다. WIFI_OFFER를 보내지 않는 구버전 태블릿에는 보내지 않습니다.
3. 태블릿은 이번 USB 세션에서 WIFI_OFFER를 보낸 경우에만 받아들이고, 저장한 뒤 결과를 보냅니다.
4. 호스트는 30초 안에 status 0을 받으면 보류 자격 증명을 확정하고, 아니면 버립니다. 이 자격 증명은 QR 페어링과 같은 저장소에 들어가고 같은 방식으로 철회됩니다.

## 호환성

- USB 프로토콜 v1의 바이트는 바뀌지 않았습니다. `protocol/vectors/v1.json`의 기존 항목은 바이트가 같고, CAPS 기댓값에 `wifiPairing` 키가 추가되었습니다.
- CAPS bit 5를 모르는 구버전 태블릿은 이 비트를 무시합니다. 새 control type은 구버전 쪽에서 알 수 없는 type으로 건너뜁니다.
  다만 위 조건 때문에 구버전 상대에게는 애초에 보내지 않습니다.
- 인증 단계의 알 수 없는 메시지·필드는 거부합니다(fail closed). 미디어 단계의 알 수 없는 type은 기존 규칙대로 건너뜁니다.

## 의존성과 자격 증명 저장소

W0b에서 정한 기본값입니다. 버전 고정과 라이선스 고지는 실제로 추가하는 마일스톤에서 합니다.

| 영역 | Android | macOS | Windows | Ubuntu |
| --- | --- | --- | --- | --- |
| TLS | 플랫폼 `SSLSocket`(Conscrypt, API 29+에서 TLS 1.3) + `SpkiPinTrustManager` | Network.framework `NWListener` | Python `ssl`(python.org 빌드의 OpenSSL 3) | Python `ssl`(시스템 OpenSSL 3) |
| 호스트 신원 생성 | 해당 없음(클라이언트) | `SecKeyCreateRandomKey` P-256 + 직접 만든 DER 인증서(의존성 없음, 스파이크로 확인) | .NET 8 ECDsa + CertificateRequest | OpenSSL CLI |
| HMAC·난수 | `javax.crypto.Mac`, `SecureRandom` | CryptoKit, `SystemRandomNumberGenerator` | `hmac`, `secrets` | 같음 |
| 비밀 저장 | Android Keystore AES-GCM 키로 secret 암호화, 핀·메타데이터는 앱 전용 저장소. `allowBackup=false`가 이미 설정됨 | 사용자 전용 파일(폴더 0700, 파일 0600, Time Machine 제외) | DPAPI(ProtectedData, CurrentUser)로 암호화한 사용자별 파일 | Secret Service(libsecret GI, `gir1.2-secret-1`). 없으면 세션 한정 페어링 |
| TLS 개인 키 보관 | 해당 없음 | 같은 폴더의 사용자 전용 파일 | Python `ssl`은 파일 경로로만 키를 읽으므로, 암호화된 PKCS#8 PEM과 DPAPI로 보호한 암호 | 같은 방식, 암호는 Secret Service |
| 발견 | `NsdManager`, `MulticastSocket` + `WifiManager.MulticastLock`(`CHANGE_WIFI_MULTICAST_STATE` 권한) | Bonjour(`NWListener.service`/`NWBrowser`, `NSBonjourServices`), UDP는 BSD 소켓 또는 `NWConnectionGroup`. `NSLocalNetworkUsageDescription` 필요 | 표준 `socket` UDP. mDNS는 선택: python-zeroconf(LGPL-2.1) | 표준 `socket` UDP. mDNS는 선택: python-zeroconf |
| QR | 스캔: ZXing core 3.5.4(Apache-2.0) + CameraX, 또는 zxing-android-embedded 4.3.0(Apache-2.0, 카메라 포함). Play services 없음 | 생성: CoreImage `CIQRCodeGenerator` | 생성: QRCoder(MIT) 등 | 생성: `python3-qrcode`(BSD) 등 |

**스파이크에서 확인한 제약**

- macOS 14의 공개 API로는 키체인 없이 `SecIdentity`를 만들 수 없습니다(`kSecImportToMemoryOnly`는 macOS 15부터).
  그래서 공개 헤더에 없지만 macOS 10.12부터 Security.framework가 내보내는 `SecIdentityCreate`를 씁니다.
  로그인 키체인은 쓰지 않습니다(2026-12-22). Apple 팀 서명이 없는 앱은 키체인이 접근 권한을 빌드 해시(cdhash)에 묶으므로,
  인증서가 같아도 다시 빌드하거나 업데이트할 때마다 로그인 암호를 묻습니다.
  대신 같은 사용자 계정으로 실행되는 다른 프로그램은 이 파일을 읽을 수 있습니다.
- JDK·Android의 일반 `X509TrustManager`는 플랫폼이 감싸서 추가 검사를 할 수 있으므로 `X509ExtendedTrustManager`를 상속합니다.
  Android lint의 `CustomX509TrustManager` 경고가 날 수 있습니다(의도한 것).

## 공통 테스트 벡터

`protocol/vectors/wifi_v1.json`이 이 문서의 기계 판독 버전입니다. 생성기는 표준 라이브러리만 쓰고 결과는 항상 같습니다.

```
python3 protocol/vectors/generate_wifi.py   # wifi_v1.json
python3 protocol/vectors/generate.py        # v1.json (CAPS bit 5 포함)
```

| 묶음 | 내용 |
| --- | --- |
| `constants` | 위 상수 |
| `preface` | 정규형, 기능 비트 마스킹, 버전 불일치, Otter가 아닌 상대(HELLO, HTTP) |
| `frames` | 붙어 온 두 메시지, 길이 0·16 KiB+1 거부, 정확히 16 KiB, 잘린 본문, HELLO 패킷 |
| `messages` | 모든 메시지 정규형과 오류 코드, 중복 키(이스케이프 포함), BOM, 잘못된·overlong UTF-8, 짝 없는 서로게이트, 소수·지수·음수·앞자리 0·2^53, 패딩·표준 알파벳·비정규 base64url, 길이 오류, label 경계 |
| `pinProofs` | 여섯 자리 숫자, 116바이트 salt와 PBKDF2 결과 3개 |
| `proofs` | transcript 바이트와 MAC 3개, 필드 하나씩 바꾼 불일치 6개 |
| `spkiPin` | 고정 테스트 인증서(개인 키 폐기), SPKI DER, 핀 |
| `invitations` | 정규형, 공백 제거, 시계 차이 경계, 접두사·패딩·크기·중복 키·필드 오류, 엔드포인트 문법 |
| `discovery` | PROBE·ANNOUNCE·REPLY 정규형, 한국어 label, 512바이트 경계, 잘못된 데이터그램 |
| `controls` | 0x12–0x17 정규형과 무시해야 하는 본문 |

## W0b 스파이크 결과(2026-12-11, 로컬 macOS 15.6)

| 확인 | 결과 |
| --- | --- |
| Python 루프백 TLS 1.3(OpenSSL 3.6): 정확한 핀 통과, 다른 핀은 애플리케이션 바이트 전에 중단, 페어링 → 재연결 → HELLO, 잘못된 secret·재사용 증명·모르는 peer·잘못된 토큰 거부, 읽기 취소, 멈춘 핸드셰이크 중단 | 통과(`test_wifi_tls_spike.py`) |
| Swift 루프백 TLS 1.3(Network.framework): 직접 만든 P-256 인증서로 서버, verify block으로 핀 확인, HMAC 증명, 잘못된 핀, 취소 | 통과(`WifiTLSSpikeTests`. Xcode 없이 XCTest 대체 하네스로 실행, CI에서 XCTest로 실행) |
| JVM TLS 1.3(JDK 21 JSSE) + `SpkiPinTrustManager`: 같은 항목 | 통과(`WifiPinningTest`, kotlinc + JUnit으로 실행) |
| Swift 클라이언트 → Python 호스트, JVM 클라이언트 → Python 호스트 | 통과(`OTTER_WIFI_INTEROP=1`일 때만 실행) |
| JVM 클라이언트 → Swift 호스트 | 수동 확인 통과(저장소에 포함하지 않은 임시 하네스) |
| 실제 Android(Conscrypt) 기기, 태블릿 TLS CPU 비용, 패키지된 앱의 자격 증명 저장 경로 | 아직 안 함. W2 전에 실기에서 확인 |
