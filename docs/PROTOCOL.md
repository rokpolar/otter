# Otter USB 디스플레이 프로토콜 v1

Android 태블릿(`android/.../Protocol.kt`)과 세 호스트(`apple/.../Protocol.swift`,
`sidecar_host/myapp_sidecar/protocol.py`)가 같은 바이트 형식을 사용합니다.
이 문서는 세 구현이 공통으로 지켜야 하는 계약입니다. 구현을 바꾸면 이 문서와 테스트를 함께 바꿉니다.

## 전송 계층

| 연결 방식 | 호스트 | 태블릿 쪽 엔드포인트 |
| --- | --- | --- |
| ADB | macOS, Windows, Ubuntu | `127.0.0.1:27183` TCP 서버(루프백 연결만 허용). 호스트는 `adb -s <serial> forward`로 접속합니다. |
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

대괄호 필드는 선택 필드입니다. 수신 측은 없으면 기본값(fps 60, 18 Mbps, 기울기 0)을 사용하고,
알 수 없는 추가 후행 바이트가 있어도 실패하지 않아야 합니다. FRAME은 예외로, 후행 바이트가 있으면 손상 패킷입니다.

## 확장 규칙

1. **알 수 없는 type은 건너뜁니다.** 세 구현 모두 길이만큼 읽고 무시하며 세션을 끊지 않습니다.
   2026-12-01 이전 macOS 호스트는 알 수 없는 type에서 세션을 종료했습니다(이번 변경에서 수정).
   따라서 새 선택 패킷은 상대가 이 버전 이상임을 확인한 뒤에만 보내는 것이 안전합니다.
2. 기존 패킷의 의미나 필수 필드를 바꾸려면 HELLO `version`을 올립니다. 현재 구현은 버전 1만 수락합니다.
3. 새 기능은 선택 패킷으로 추가합니다. 0x10–0x3F는 작업 공간(모드 전환, 능력 교환, 생산성 동기화) 용도로 예약합니다.
4. 디스플레이 전송과 생산성 데이터는 분리합니다. 생산성 패킷이 실패해도 영상 세션을 끊지 않고,
   영상 세션이 끊겨도 생산성 데이터는 각 기기의 로컬 저장소에 남아 있어야 합니다.

## 검증 범위

| 항목 | 테스트 |
| --- | --- |
| HELLO 골든 바이트, CONFIG 배치, 조각난 소켓 읽기 | `sidecar_host/tests/test_protocol.py` |
| 알 수 없는 type을 무시하고 TOUCH 계속 처리 | `test_session.py`(Python), `ProtocolTest.readerKeepsStreamAlignedAcrossUnknownPacketTypes`(Android), `ProtocolCancellationTests.testUnknownPacketTypeIsSkipped`(macOS, CI에서 실행) |
| FRAME 손상 패킷 거부 | `ProtocolTest`(Android) |
| 읽기 취소 | `ProtocolCancellationTests`(macOS) |

세 구현이 공유하는 테스트 벡터 파일은 아직 없습니다. 로드맵 P1 항목입니다.
