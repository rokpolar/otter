# Otter USB 디스플레이 프로토콜 v1

Android 태블릿(`android/.../Protocol.kt`)과 세 호스트(`apple/.../Protocol.swift`,
`sidecar_host/otter_sidecar/protocol.py`)가 같은 바이트 형식을 사용합니다.
이 문서는 세 구현이 공통으로 지켜야 하는 계약입니다. 구현을 바꾸면 이 문서와 테스트를 함께 바꿉니다.

## 전송 계층

| 연결 방식 | 호스트 | 태블릿 쪽 엔드포인트 |
| --- | --- | --- |
| ADB | macOS, Windows, Ubuntu | `127.0.0.1:27183` TCP 서버(루프백 연결만 허용). 호스트는 `adb -s <serial> forward tcp:0 tcp:27183`으로 adb가 고른 빈 포트에 접속합니다. |
| AOA | macOS | USB Accessory 스트림. USB 디버깅이 필요 없습니다. |

AOA 식별 문자열 중 manufacturer·model·version(`SubMonitor`/`SubMonitor`/`1.0`)은
`android/app/src/main/res/xml/accessory_filter.xml`과 일치해야 하므로 바꾸지 않습니다.
설명은 `Otter USB Display`, URI는 빈 문자열입니다. 이 프로젝트가 관리하지 않는 주소를 넣지 않습니다.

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

대괄호 필드는 선택 필드입니다. 수신 측은 없으면 기본값(fps 60, 18 Mbps, 기울기 0)을 사용하고,
알 수 없는 추가 후행 바이트가 있어도 실패하지 않아야 합니다. FRAME은 예외로, 후행 바이트가 있으면 손상 패킷입니다.
CONFIG의 선택 필드 묶음(10바이트)은 전부 있거나 전부 없는 것으로 처리합니다. 10바이트보다 짧으면 무시합니다.

**값 범위**

| 필드 | 규칙 |
| --- | --- |
| 길이 | 1..4 MiB. 벗어나면 본문을 읽기 전에 거부합니다. |
| HELLO width·height | 각각 1..8192. 벗어나면 거부합니다. 호스트는 받은 크기를 인코더 지원 범위에 맞춥니다(640 미만이면 1920×1200 기본값, 3840×2400 초과는 상한으로). macOS와 Python 호스트가 같은 규칙을 씁니다. |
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

- 태블릿은 마지막 연결의 지원 범위를 홈 화면과 설정 화면에 표시합니다.
- 7바이트보다 짧거나 version이 1이 아니면 무시합니다. 알 수 없는 비트, 알 수 없는 os, 후행 바이트도 무시합니다.
- 태블릿은 CAPS를 먼저 보내지 않습니다. 2026-12-01 이전 macOS 호스트는 알 수 없는 패킷에서 세션을 끊기 때문입니다. 태블릿 쪽 응답은 호스트가 태블릿 기능을 알아야 할 때 추가합니다.
- CAPS를 모르는 구버전 태블릿은 이 패킷을 건너뛰고, 구버전 호스트는 CAPS를 보내지 않습니다. 어느 쪽이든 영상 연결은 그대로입니다.

## 확장 규칙

1. **알 수 없는 type은 건너뜁니다.** 세 구현 모두 길이만큼 읽고 무시하며 세션을 끊지 않습니다.
   2026-12-01 이전 macOS 호스트는 알 수 없는 type에서 세션을 종료했습니다(이번 변경에서 수정).
   따라서 새 선택 패킷은 상대가 이 버전 이상임을 확인한 뒤에만 보내는 것이 안전합니다.
2. 기존 패킷의 의미나 필수 필드를 바꾸려면 HELLO `version`을 올립니다. 현재 구현은 버전 1만 수락합니다.
3. 새 기능은 선택 패킷으로 추가합니다. 0x10–0x3F는 세션 제어(능력 교환 CAPS 등) 용도로 예약합니다.
4. 선택 패킷 처리에 실패해도 영상 세션을 끊지 않습니다.

## 공통 테스트 벡터

`protocol/vectors/v1.json`이 위 규칙의 기계 판독 버전입니다. 세 구현이 같은 파일을 읽습니다.

| 구현 | 확인하는 것 | 테스트 |
| --- | --- | --- |
| Python 호스트(Ubuntu·Windows) | 패킷 경계, HELLO·TOUCH 파싱, CONFIG·FRAME·CAPS 직렬화 | `sidecar_host/tests/test_vectors.py` |
| macOS 호스트 | 패킷 경계, HELLO·TOUCH 파싱, CONFIG·FRAME·CAPS 직렬화 | `ProtocolVectorsTests`(CI에서 실행) |
| Android | 패킷 경계, CONFIG·FRAME·CAPS 파싱, HELLO 직렬화 | `ProtocolVectorsTest` |

`"canonical": true` 항목은 보내는 쪽이 정확히 그 바이트를 만들어야 합니다. 받는 쪽만 있는 항목은 파싱 결과만 확인합니다.
규칙을 바꾸면 `protocol/vectors/generate.py`를 고치고 `python3 protocol/vectors/generate.py`로 파일을 다시 만든 뒤,
세 구현의 테스트를 함께 통과시킵니다.

## 검증 범위

| 항목 | 테스트 |
| --- | --- |
| HELLO 골든 바이트, CONFIG 배치, 조각난 소켓 읽기 | `sidecar_host/tests/test_protocol.py` |
| 알 수 없는 type을 무시하고 TOUCH 계속 처리 | `test_session.py`(Python), `ProtocolTest.readerKeepsStreamAlignedAcrossUnknownPacketTypes`(Android), `ProtocolCancellationTests.testUnknownPacketTypeIsSkipped`(macOS, CI에서 실행) |
| FRAME 손상 패킷 거부 | `ProtocolTest`(Android) |
| 읽기 취소 | `ProtocolCancellationTests`(macOS) |

