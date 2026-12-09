# 플랫폼 기능 매트릭스

기준: 2026-12-05 `main`(`d771c3f`)의 코드. Ubuntu 실기 범위는 2026-12-06 #87 결과를 덧붙였습니다.
상태는 **코드가 있는지**를 뜻하며, "실기" 열은 실제 기기에서 확인한 기록이 있는지를 뜻합니다.

- ✅ 구현됨 · 🟡 부분 구현(조건·제약 있음) · ❌ 미지원 · 📋 계획(코드 없음)

## 보조 디스플레이 — 호스트

| 기능 | macOS 14+ | Windows 10/11 | Ubuntu GNOME Wayland | Ubuntu X11 |
| --- | --- | --- | --- | --- |
| 미러링 | ✅ ScreenCaptureKit | ✅ FFmpeg gdigrab | ✅ Mutter ScreenCast | ✅ ximagesrc |
| 화면 확장(가상 디스플레이) | 🟡 비공개 CGVirtualDisplay API(만들지 못하면 미러링으로 표시) | 🟡 사용자가 설치한 서명된 IDD 드라이버 필요(Virtual Display Driver 26.12.3로 실기 확인) | ✅ RecordVirtual | 🟡 미리 구성한 VIRTUAL/DUMMY 출력 필요 |
| 배치(좌/우/위/아래) | ✅ 드래그 배치도 | ✅ | 🟡 단순 배치만 | 🟡 |
| USB: ADB | ✅ (이번에 단일 기기 선택·`-s` 적용) | ✅ | ✅ | ✅ |
| USB: AOA(USB 디버깅 불필요) | 🟡 IOKit. USB 2.0(High Speed) 연결에서 동작: Galaxy A17, TB710FU(USB 2.0 허브 경유, 56fps, USB 디버깅을 끈 상태 포함). USB 3(SuperSpeed) 직결에서는 TB710FU의 데이터가 오가지 않음(SIDECAR-TEST 2026-12-03·04) | ❌ 📋 | ❌ 📋 | ❌ 📋 |
| 하드웨어 인코딩 | ✅ VideoToolbox(실시간 모드) | ❌ libx264 📋 | ❌ x264enc 📋 | ❌ x264enc 📋 |
| 해상도 협상 | ✅ 태블릿 기준/고정 3종 | ✅ | ✅ | ✅ |
| 주사율 | ✅ 태블릿 기준/30/60 | ✅ | ✅ | ✅ |
| 터치 → 포인터 | ✅ | ✅ | ✅ RemoteDesktop | ✅ XTest |
| 손가락 제스처(GESTURE: 스크롤·관성·오른쪽 클릭) | ✅ 연속 스크롤 이벤트 | ✅ SendInput 휠 | ✅ 포인터 축(CI 미검증) | ✅ 버튼 4–7 |
| 펜 필압·기울기 주입 | ✅ 태블릿 이벤트 | ❌ 포인터로 동작 | ❌ 포인터로 동작 | ❌ 포인터로 동작 |
| 자동 재연결 | ✅ 1초 재시도 | ✅ 1초 재시도 | ✅ | ✅ |
| 적응형 비트레이트 | ❌ 📋 | ❌ 📋 | ❌ 📋 | ❌ 📋 |
| 로컬 커서 렌더링 | ❌ 커서를 영상에 합성 | ❌ | ❌ | ❌ |

Ubuntu는 26.04 GNOME Wayland의 설치 GTK/공식 APK USB, 별도 26.04.1 Openbox/Xorg VM의
직접 USB로 화면을 확인했습니다. X11에는 모드를 갖춘 추가 VIRTUAL/DUMMY 출력 한 개가 필요합니다.
세로·네 방향·회전 복구는 확인했지만 150/200% 미러 입력 좌표, 150% 확장 유지, 없는 X11 모드의
재시도와 아이콘 문제가 남아 있습니다. 페이싱 수정은 후보 단계이며 릴리스 준비 완료를 뜻하지 않습니다.
네이티브 잠금은 GNOME Shell 세션 종료로 실패했고 절전은 시험 종료 지시로 수행하지 않았습니다.
실물 펜과 두 기기 및 24.04의 범위는 [실기 기록](SIDECAR-TEST.md)과
[#87](https://github.com/rokpolar/otter/issues/87)을 참고하세요.
| 추가 설치 없이 실행 | ✅ (adb는 ADB 모드에서만) | ❌ Python·FFmpeg·adb 필요. 서명 없이 배포하며 Smart App Control이 켜진 PC는 미지원(#63) | ❌ apt 패키지 필요 | ❌ |
| CI 빌드·테스트 | ✅ macos-26 | ✅ windows-latest | ✅ 헤드리스 GNOME | ✅ Xvfb |
| 실기 확인 기록 | ✅ 2026-10 (ADB, Lenovo TB710FU) | 🟡 2026-12 (ADB, TB710FU, Python 호스트로 확인. 12월 5일 공식 Android v1.1.1 설치·서명 대조. WPF 화면·설정·클립보드는 Windows Server CI에서 확인. Windows 11 Smart App Control On은 #63으로 차단, 실제 WPF+USB 검증은 #84) | ❌ | ❌ |

## 보조 디스플레이 — Android 클라이언트(Android 10+)

| 기능 | 상태 | 비고 |
| --- | --- | --- |
| H.264 하드웨어 디코딩 | ✅ | MediaCodec, Android 11+ `KEY_LOW_LATENCY` |
| 단일 복사 디코더 입력 | ✅ | 읽기 버퍼 → 코덱 버퍼 직접 복사 |
| ADB(루프백 TCP) / AOA | ✅ / ✅ | |
| 터치 모드(전체/펜만/끔) | ✅ | |
| 펜 필압·기울기 전송 | ✅ | 호스트 주입은 macOS만 |
| 펜 옆 버튼 → 오른쪽 클릭 | ✅ | 버튼을 누른 채 펜을 대면 GESTURE 오른쪽 클릭(GESTURE를 처리하는 호스트). 단위 테스트만 했고 실기는 아직(S Pen 없음) |
| Samsung 자동 차단 안내 | ✅ | Samsung 기기의 홈 화면에만 "자동 차단을 끄세요" 안내 표시(USB 케이블 명령 차단 → ADB 불가). 실기 표시 확인은 아직 |
| 로컬 잉크 미리보기·모션 예측 | ✅ | `InkOverlayView`, `input-motionprediction` |
| 세로 방향 (스마트폰) | 🟡 | 연결할 때의 방향으로 고정. 세로로 연결하면 호스트에 세로 디스플레이를 만듦. Mac은 실기에서 확인: 태블릿 TB710FU(1200×1920)와 스마트폰 Galaxy A17(886×1920, BENCHMARKS 9절)의 화면·터치 위치·연결 중 회전 고정. Windows 호스트도 TB710FU 세로 확장(1200×1920)에서 확인. Ubuntu 26.04 Wayland/X11도 세로 연결·영상을 확인했으며 실물 펜 정밀도는 후속 |
| 분할 화면·자유 창 | ✅ | HELLO는 앱 창 크기(Android 11+)라 호스트가 보이는 창 모양의 디스플레이를 만듦. 연결 중 창 크기가 바뀌면 비율을 지켜 창 안에 맞추고, 다음 연결부터 새 크기. Galaxy A17 자유 창(901×1953), TB710FU 분할 화면(1590×1850, 터치 2px 이내, 분할 해제 후 연결 유지) 확인 |
| 앱 화면 재생성(다크 모드 등) | ✅ | 연결이 끊긴 뒤 자동으로 다시 연결. Galaxy A17에서 첫 화면까지 약 1.5초 |
| 알 수 없는 패킷 무시 | ✅ | 테스트 추가 |

## 세션·설정

| 기능 | Android | macOS | Windows | Ubuntu |
| --- | --- | --- | --- | --- |
| 설정 저장 | ✅ | ✅ | ✅ `%APPDATA%/Otter/sidecar.json` | ✅ `~/.config/otter/sidecar.json` |
| 태블릿별 설정 기억·재연결 시 복원 | ❌ 📋 | ❌ 📋 | ❌ 📋 | ❌ 📋 |
| 호스트 지원 범위 전달(CAPS, 호스트 → 태블릿) | ✅ 수신·마지막 연결 표시 | ✅ 송신 | ✅ 송신 | ✅ 송신 |
| 태블릿 → 호스트 기능 협상 | ❌ | ❌ | ❌ | ❌ |

Otter는 사이드카 전용 앱입니다. 생산성 기능은 별도 앱의 범위입니다.
