# 저장소 감사 보고서 (2026-12-01)

대상: `main` 467da1f "feat. Launch Otter as a standalone USB display app" 및
작업 브랜치 `fix/protocol-compat-and-release-readiness`.
표기: **[확인]** 코드·명령으로 직접 확인, **[추정]** 코드 근거는 있으나 실기 미확인, **[제안]** 개선 제안.

## 1. 가장 중요한 결론

**생산성 기능은 이 저장소에 존재하지 않습니다. [확인]**

- 할 일, 노트, 캘린더, 파일 서버, 위젯, 동기화, FastAPI, SQLite, Docker 관련 소스·테스트·설정이 없습니다.
- 흔적만 남아 있습니다: `.gitignore`의 `server/todo-api/.venv/`, `server/data/`, `server/backups/`,
  `docs/SIDECAR-HOSTS.md`의 "동기화 서버 토큰이나 기존 할 일 설정과 섞지 않습니다".
- 단일 커밋 이력이므로 원래 저장소에서 USB 디스플레이 부분만 분리한 것으로 보입니다. [추정]
- 홈 디렉터리 5단계 깊이까지 `todo-api` 디렉터리를 찾았지만 없었습니다. [확인]

따라서 "기존 생산성 기능 개선", "기존 FastAPI·SQLite 유지"는 이 저장소 기준으로 적용할 대상이 없습니다.
원본 서버 코드를 되살릴지, 새로 만들지는 사용자 결정이 필요합니다([PRODUCT-STRATEGY.md](PRODUCT-STRATEGY.md) §5).

## 2. 구성

| 경로 | 역할 | 언어·스택 | 규모 |
| --- | --- | --- | --- |
| `android/` | 태블릿 수신기(유일한 클라이언트) | Kotlin, MediaCodec, View 시스템 | 소스 14개, 테스트 4개 |
| `apple/` | macOS 호스트 | Swift/SwiftUI, ScreenCaptureKit, VideoToolbox, IOKit(C), 비공개 CGVirtualDisplay(ObjC) | 소스 17개, 테스트 3개(+1) |
| `sidecar_host/` | Windows·Ubuntu 공통 호스트 엔진 | Python 3.10+, GStreamer/FFmpeg, D-Bus, XTest, Win32 ctypes | 모듈 15개, 테스트 7개 |
| `windows/` | Windows 셸 | WPF(.NET 8), Python 엔진을 NDJSON stdin/stdout으로 구동 | 프로젝트 3개 |
| `linux/` | Ubuntu 셸 | GTK4/libadwaita(PyGObject), Meson, .deb | 모듈 5개 |
| `.github/workflows/` | CI | Android·Apple·Ubuntu·Windows 각각 | 4개 |

## 3. 기준선(Baseline) — 이번 감사에서 실행한 결과

| 항목 | 결과 | 환경 |
| --- | --- | --- |
| Android `testDebugUnitTest` | 15/15 통과 (변경 후 16/16) [확인] | 이 Mac, Android Studio JBR 17 |
| Android `assembleDebug`, `bundleRelease` | 성공 [확인] | 〃 |
| Android `lintDebug` | 오류 0, 경고 24 [확인] | 〃 |
| Python 호스트 테스트 | 23개 중 16 통과, 7 건너뜀(GStreamer/GNOME/X11 필요) [확인] | macOS, Python 3.13 |
| Swift `swift build -c release` | 성공 [확인] | Command Line Tools |
| Swift `swift test` | **실행 불가** — CLT에 XCTest 없음 [확인]. CI(macos-26)에서만 실행 | |
| Windows `dotnet build` | 미실행 — WPF는 Windows 필요 | |
| 실기(태블릿) | 미실행 — `adb devices`에 기기 없음 [확인] | |

성능 기준선은 기존 실기 기록만 있습니다. [BENCHMARKS.md](BENCHMARKS.md)를 참고하세요.

## 4. 발견 사항

### P0 — 안정성·보안·핵심 호환성

| # | 내용 | 근거 | 상태 |
| --- | --- | --- | --- |
| A1 | macOS `readPacket`이 알 수 없는 패킷 type에서 예외 → 터치 리더 종료 → 세션 끊김. Android·Python은 무시. 어떤 확장 패킷도 Mac 연결을 끊는 구조 | `Protocol.swift` 기존 211행, `StreamSession.swift` 427행 | **수정**: 건너뛰도록 변경, 3개 플랫폼 테스트 추가 |
| A2 | macOS ADB가 `adb devices` 출력에 `\tdevice`가 있는지만 확인하고 `-s` 없이 `forward`. 기기 2대·에뮬레이터·네트워크 adb 대상이 있으면 실패하거나 다른 기기로 연결될 수 있음. Python 호스트는 이미 USB 기기 1대만 선택 | `AdbTransport.swift` | **수정**: `AdbDeviceList`로 같은 규칙 적용, 모든 adb 호출에 `-s` |
| A3 | AOA 핸드셰이크가 URI로 `https://github.com/submonitor`(이 프로젝트 소유가 아닌 계정으로 보임)를 보냄. 앱 미설치 시 Android가 이 주소를 사용자에게 제시 | `aoa_usb.c` 197행 | **수정**: URI 비움, 설명을 `Otter USB Display`로. 필터 일치 필드는 유지 |
| A4 | Android 릴리스 서명·AAB 구성 없음. CI는 미서명 APK만 생성 | `build.gradle.kts` | **수정**: `secrets.properties`/환경변수 기반 선택 서명, CI에 `bundleRelease` 추가 |
| A5 | `targetSdk 36` + `screenOrientation="landscape"`. Android 16의 큰 화면(sw≥600dp)에서는 방향·크기 제한이 무시됨. HELLO는 항상 가로 해상도를 보내므로 세로 사용 시 레터박스·재연결 가능 | `AndroidManifest.xml`, `AppSettings.resolveResolution` | 미수정 [추정] — 실기 확인 필요 |
| A6 | `applicationId = com.rokpolar.myapp`. 첫 Play 업로드 후 바꿀 수 없음 | `build.gradle.kts` | 사용자 결정 필요 |
| A7 | 저장소에 LICENSE 파일 없음 | 루트 | 사용자 결정 필요 |
| A8 | macOS 확장 디스플레이는 비공개 CGVirtualDisplay API 사용. Mac App Store 배포 불가, OS 업데이트로 깨질 수 있음 | `virtual_display.m`, `SIDECAR-TEST.md` | 위험 문서화 |

### P1 — 일관성·통합

| # | 내용 |
| --- | --- |
| B1 | 프로토콜이 Swift·Kotlin·Python 3곳에 중복 구현됐고 공유 테스트 벡터가 없음. HELLO 범위 검증도 다름(Python 640–3840×640–2400 거부, Swift는 클램프, Kotlin은 1–8192) |
| B2 | 능력 교환(capability negotiation) 패킷이 없음. 호스트가 태블릿이 지원하는 기능을, 태블릿이 호스트 OS의 지원 범위(필압, 확장 가능 여부)를 알 수 없음 |
| B3 | 용어 불일치: 사용자 화면에 "MyApp"(Python·WPF 안내 문구), "사이드카"(Apple의 기능명과 같음), "Otter"가 섞여 있음 |
| B4 | macOS 오류 문구 일부 영어(`TransportError` 등). 이번에 ADB 관련 문구만 한국어로 맞춤 |
| B5 | 모드는 확장/미러링 두 가지뿐. 생산성·하이브리드 모드 없음(생산성 기능 자체가 없음) |
| B6 | 설정이 플랫폼마다 따로 저장(Mac UserDefaults, Windows `%APPDATA%/MyApp`, Ubuntu `~/.config/myapp`, Android SharedPreferences `submonitor_settings`). 공통 스키마·프로필 없음 |
| B7 | macOS는 고정 호스트 포트 27183, Python 호스트는 `tcp:0` 동적 포트. 다른 프로그램이 27183을 쓰면 Mac만 실패 [추정] |

### P2 — 성능·자동화

| # | 내용 |
| --- | --- |
| C1 | Windows·Ubuntu 인코딩은 소프트웨어(libx264/x264enc)만 사용. 하드웨어 인코더(Media Foundation, VA-API, NVENC) 경로 없음 |
| C2 | 적응형 비트레이트 없음. 비트레이트는 고정 프리셋(8/18/30 Mbps) |
| C3 | 로컬 커서 렌더링 없음. 모든 호스트가 커서를 영상에 합성(`showsCursor = true`, `-draw_mouse`, `cursor-mode`, `show-pointer=true`) [확인] |
| C4 | 성능 측정이 수동 로그 기반. 자동 벤치마크 하네스 없음 |
| C5 | Windows·Ubuntu는 AOA 미지원(ADB 전용 → USB 디버깅 필수) |
| C6 | Windows 호스트는 Python·FFmpeg·adb를 사용자가 별도 설치해야 함. 비전문가 온보딩 장벽 |

### 문서와 구현의 차이

| 문서 | 차이 | 조치 |
| --- | --- | --- |
| `SIDECAR-TEST.md` 절차 | `apple/.build/MyApp.app`을 엶 → 실제 번들은 `Otter.app` | 이번에 수정 |
| `SIDECAR-TEST.md` 10월 기록 | `:feature-sidecar` 모듈은 현재 없음(`:app`) | 과거 기록이므로 유지, 주석 추가 |
| `SIDECAR-HOSTS.md` | "동기화 서버 토큰·할 일 설정" 언급 → 해당 기능 없음 | 유지(설정 분리 원칙 자체는 유효) |
| README | 생산성 기능 언급 없음 → 구현과 일치 | — |

### 중복·불필요 의존성

- 불필요한 외부 의존성은 발견하지 못했습니다. Android는 AndroidX core/appcompat/material/motionprediction만 사용합니다. [확인]
- Python 호스트는 표준 라이브러리 + 시스템 GStreamer/FFmpeg만 사용합니다. [확인]
- 중복은 프로토콜 3중 구현(언어가 달라 불가피)과 플랫폼별 설정 저장소입니다.

## 5. 이번 변경으로 남은 한계

- macOS 변경(A1, A2)은 로컬에서 `swift build` 성공과 임시 실행 파일 검증만 했습니다. XCTest는 CI에서 실행됩니다.
- 실기 태블릿·Windows·Ubuntu 그래픽 세션에서 재확인하지 않았습니다.
- A5~A8은 사용자 결정 또는 실기 확인이 필요합니다.
