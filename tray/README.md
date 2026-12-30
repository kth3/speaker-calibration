# Eris EQ · Windows 트레이 앱

스피커와 이어폰이 같은 출력 단자를 쓸 때, 스킬이 추가한 스피커 보정만 전환합니다. **장치를 자동 감지하거나 변경하지 않으며** 기존 EQ, 하드웨어 노브와 ASIO 경로는 제어하지 않습니다. 아이콘은 마지막으로 확인한 파일 상태이지 음향 측정 결과가 아닙니다.

## 빌드와 실행

Windows x64, 기본 경로의 Equalizer APO, Rust stable MSVC x64, Visual Studio C++ Build Tools, Windows SDK(rc.exe)가 필요합니다. 스킬로 실제 보정을 적용하고 재측정한 뒤, 스킬 루트에서 아래 예시를 사용합니다. 가상환경과 plan.json은 본인의 실제 경로로 지정하세요.

```powershell
$py = '.\.speaker-venv\Scripts\python.exe'
$app = Join-Path $env:LOCALAPPDATA 'SpeakerCalibration\ErisEQ-rust.exe'
& $py tray/build.py runs/before/plan.json --out $app
if ($LASTEXITCODE -eq 0) { Start-Process -FilePath $app -WindowStyle Hidden }
```

- 빌드는 적용 전 백업과 현재 config.txt가 계획에 맞는지 읽기 전용으로 확인합니다. 콘솔의 Restore / Preview only는 복구 가능 여부 검사입니다. 설정이나 시작프로그램을 변경하지 않습니다. 기존 실행 파일을 덮어쓰지 않습니다.
- 실행 파일에는 해당 PC의 보정 블록(장치 ID 포함)과 두 상태의 해시가 들어갑니다. 다른 PC에는 실행 파일이 아니라 소스만 옮기고 새로 측정·빌드하세요. 실행할 때 Python은 필요 없습니다.
- **Ctrl+Alt+E** 또는 우클릭 메뉴 상단으로 전환합니다. 흰색 스피커는 적용, 회색 헤드폰은 해제입니다. 좌클릭은 현재 설정을 다시 읽고 알림을 표시합니다. 앱 종료 후에도 마지막 설정이 유지됩니다.
- 자동 시작을 원하면 실행 파일의 바로 가기를 Win+R → `shell:startup` 폴더에 넣습니다. 해제는 해당 바로 가기를 휴지통으로 옮기면 됩니다.
- 키 등록 실패 시 기존 앱이나 단축키 충돌을 확인하세요. 기본 권한으로 config.txt가 있는 폴더에 파일 생성과 교체가 가능해야 합니다. 다른 편집기로 변경한 내용은 임의로 덮어쓰지 않습니다. 오류 시 Windows 알림에 표시된 원인을 보고 권한과 파일 차이를 먼저 확인하세요.
- **OFF는 복구가 아닙니다.** OFF에서는 관리 블록을 주석으로 남깁니다. 완전히 되돌리려면 앱 종료 후 기존 계획으로 `restore` 미리보기와 적용을 진행하세요. ON/OFF 모두 복구할 수 있습니다. 재보정 후에는 새 파일명으로 다시 빌드하고 바로 가기도 갱신하세요.

## 아이콘

[Google Material Icons Round](https://github.com/google/material-design-icons)에서 가져온 speaker, headset, info, error_outline, power_settings_new PNG를 사용합니다. 상태별 PNG에 색상과 크기를 반영했으며 speaker.ico는 speaker를 재가공했습니다. [Apache License 2.0](LICENSE.txt)은 이 아이콘에 적용됩니다.

## Rust 빌드와 검사

빌드 도구는 Python으로 계획과 백업의 일치를 확인하고 Windows SDK 리소스 컴파일러와 Cargo를 호출합니다. 실행 파일에는 해당 PC의 프로필과 이미지가 포함되며 Python이나 .NET 런타임이 필요 없습니다. 처음에는 Cargo 의존성을 내려받습니다. 배포용 빌드는 반드시 build.py로 수행하세요. 개인별 실행 파일과 프로필을 커밋하지 마세요.

- 화면 리소스는 native/art 아래의 PNG입니다. 상태 번호 0/1/2는 해제/적용/오류, 메뉴 끝 번호 0/1/2/3은 선택 없음/전환/확인/종료입니다. 레이아웃을 바꿀 때는 native/src/main.rs의 클릭 영역도 맞추세요.
- --check: 설정 읽기 전용(적용 0, 해제 10, 오류 2). --preview: 실행 파일 옆에 preview.png 생성. --smoke: 설정과 이미지 확인 후 14초 대기, 단축키와 트레이를 등록하지 않습니다.
- 프로젝트 루트에서 가상환경 Python으로 python -m unittest discover -s tests -p test_tray.py 실행. 임시 설정에서 빌드·미리보기·전환·외부 편집 거부·파일 잠금·보정 블록 검증을 수행합니다.
