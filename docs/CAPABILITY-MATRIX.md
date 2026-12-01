# 플랫폼 기능 매트릭스

기준: 2026-12-01 `main` 브랜치의 코드.
상태는 **코드가 있는지**를 뜻하며, "실기" 열은 실제 기기에서 확인한 기록이 있는지를 뜻합니다.

- ✅ 구현됨 · 🟡 부분 구현(조건·제약 있음) · ❌ 미지원 · 📋 계획(로드맵에 있음, 코드 없음)

## 보조 디스플레이 — 호스트

| 기능 | macOS 14+ | Windows 10/11 | Ubuntu GNOME Wayland | Ubuntu X11 |
| --- | --- | --- | --- | --- |
| 미러링 | ✅ ScreenCaptureKit | ✅ FFmpeg gdigrab | ✅ Mutter ScreenCast | ✅ ximagesrc |
| 화면 확장(가상 디스플레이) | 🟡 비공개 CGVirtualDisplay API | 🟡 사용자가 설치한 서명된 IDD 드라이버 필요 | ✅ RecordVirtual | 🟡 미리 구성한 VIRTUAL/DUMMY 출력 필요 |
| 배치(좌/우/위/아래) | ✅ 드래그 배치도 | ✅ | 🟡 단순 배치만 | 🟡 |
| USB: ADB | ✅ (이번에 단일 기기 선택·`-s` 적용) | ✅ | ✅ | ✅ |
| USB: AOA(USB 디버깅 불필요) | ✅ IOKit | ❌ 📋 | ❌ 📋 | ❌ 📋 |
| 하드웨어 인코딩 | ✅ VideoToolbox(실시간 모드) | ❌ libx264 📋 | ❌ x264enc 📋 | ❌ x264enc 📋 |
| 해상도 협상 | ✅ 태블릿 기준/고정 3종 | ✅ | ✅ | ✅ |
| 주사율 | ✅ 태블릿 기준/30/60 | ✅ | ✅ | ✅ |
| 터치 → 포인터 | ✅ | ✅ | ✅ RemoteDesktop | ✅ XTest |
| 손가락 제스처(GESTURE: 스크롤·관성·오른쪽 클릭) | ✅ 연속 스크롤 이벤트 | ✅ SendInput 휠 | ✅ 포인터 축(CI 미검증) | ✅ 버튼 4–7 |
| 펜 필압·기울기 주입 | ✅ 태블릿 이벤트 | ❌ 포인터로 동작 | ❌ 포인터로 동작 | ❌ 포인터로 동작 |
| 자동 재연결 | ✅ 1초 재시도 | ✅ 1초 재시도 | ✅ | ✅ |
| 적응형 비트레이트 | ❌ 📋 | ❌ 📋 | ❌ 📋 | ❌ 📋 |
| 로컬 커서 렌더링 | ❌ 커서를 영상에 합성 | ❌ | ❌ | ❌ |
| 추가 설치 없이 실행 | ✅ (adb는 ADB 모드에서만) | ❌ Python·FFmpeg·adb 필요 | ❌ apt 패키지 필요 | ❌ |
| CI 빌드·테스트 | ✅ macos-26 | ✅ windows-latest | ✅ 헤드리스 GNOME | ✅ Xvfb |
| 실기 확인 기록 | ✅ 2026-10 (ADB, Lenovo TB710FU) | ❌ | ❌ | ❌ |

## 보조 디스플레이 — Android 클라이언트(Android 10+)

| 기능 | 상태 | 비고 |
| --- | --- | --- |
| H.264 하드웨어 디코딩 | ✅ | MediaCodec, Android 11+ `KEY_LOW_LATENCY` |
| 단일 복사 디코더 입력 | ✅ | 읽기 버퍼 → 코덱 버퍼 직접 복사 |
| ADB(루프백 TCP) / AOA | ✅ / ✅ | |
| 터치 모드(전체/펜만/끔) | ✅ | |
| 펜 필압·기울기 전송 | ✅ | 호스트 주입은 macOS만 |
| 로컬 잉크 미리보기·모션 예측 | ✅ | `InkOverlayView`, `input-motionprediction` |
| 태블릿 세로 방향 | 🟡 | 가로 고정 선언. Android 16 큰 화면에서는 선언이 무시됨(실기 미확인) |
| 알 수 없는 패킷 무시 | ✅ | 테스트 추가 |

## 세션·설정

| 기능 | Android | macOS | Windows | Ubuntu |
| --- | --- | --- | --- | --- |
| 설정 저장 | ✅ | ✅ | ✅ `%APPDATA%/Otter/sidecar.json` | ✅ `~/.config/otter/sidecar.json` |
| 태블릿별 설정 기억·재연결 시 복원 | ❌ 📋 | ❌ 📋 | ❌ 📋 | ❌ 📋 |
| 호스트 지원 범위 전달(CAPS, 호스트 → 태블릿) | ✅ 수신·마지막 연결 표시 | ✅ 송신 | ✅ 송신 | ✅ 송신 |
| 태블릿 → 호스트 기능 협상 | ❌ | ❌ | ❌ | ❌ |

Otter는 사이드카 전용 앱입니다. 생산성 기능은 별도 앱의 범위입니다.
