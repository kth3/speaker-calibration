# Eris EQ · Windows 트레이 앱

스피커와 이어폰이 같은 출력 단자를 쓸 때, 스킬이 추가한 스피커 보정만 전환합니다. **장치를 자동 감지하거나 변경하지 않으며** 기존 EQ, 하드웨어 노브와 ASIO 경로는 제어하지 않습니다. 아이콘은 마지막으로 확인한 파일 상태이지 음향 측정 결과가 아닙니다.

## 빌드와 실행

Windows x64, 기본 경로의 Equalizer APO, Windows .NET Framework 4.x의 64비트 컴파일러(csc.exe)가 필요합니다. 스킬로 실제 보정을 적용하고 재측정한 뒤, 스킬 루트에서 아래 예시를 사용합니다. 가상환경과 plan.json은 본인의 실제 경로로 지정하세요.

```powershell
$py = '.\.speaker-venv\Scripts\python.exe'
$app = Join-Path $env:LOCALAPPDATA 'SpeakerCalibration\ErisEQ.exe'
& $py tray/build.py runs/before/plan.json --out $app
if ($LASTEXITCODE -eq 0) { Start-Process -FilePath $app -WindowStyle Hidden }
```

- 빌드는 적용 전 백업과 현재 config.txt가 계획에 맞는지 읽기 전용으로 확인합니다. 콘솔의 Restore / Preview only는 복구 가능 여부 검사입니다. 설정이나 시작프로그램을 변경하지 않습니다. 기존 실행 파일을 덮어쓰지 않습니다.
- 실행 파일에는 해당 PC의 보정 블록(장치 ID 포함)과 두 상태의 해시가 들어갑니다. 다른 PC에는 실행 파일이 아니라 소스만 옮기고 새로 측정·빌드하세요. 실행할 때 Python은 필요 없습니다.
- **Ctrl+Alt+E** 또는 우클릭 메뉴 상단으로 전환합니다. 민트 스피커는 적용, 회색 헤드폰은 해제입니다. 좌클릭은 현재 설정을 다시 읽고 알림을 표시합니다. 앱 종료 후에도 마지막 설정이 유지됩니다.
- 자동 시작을 원하면 실행 파일의 바로 가기를 Win+R → `shell:startup` 폴더에 넣습니다. 해제는 해당 바로 가기를 휴지통으로 옮기면 됩니다.
- 키 등록 실패 시 기존 앱이나 단축키 충돌을 확인하세요. 기본 권한으로 config.txt가 있는 폴더에 파일 생성과 교체가 가능해야 합니다. 다른 편집기로 변경한 내용은 임의로 덮어쓰지 않습니다. 오류 시 Windows 알림에 표시된 원인을 보고 권한과 파일 차이를 먼저 확인하세요.
- **OFF는 복구가 아닙니다.** OFF에서는 관리 블록을 주석으로 남깁니다. 완전히 되돌리려면 앱 종료 후 기존 계획으로 `restore` 미리보기와 적용을 진행하세요. ON/OFF 모두 복구할 수 있습니다. 재보정 후에는 새 파일명으로 다시 빌드하고 바로 가기도 갱신하세요.

## 아이콘

[Google Material Icons Round](https://github.com/google/material-design-icons)에서 가져온 speaker, headset, info, error_outline, power_settings_new PNG를 사용합니다. 앱에서 색상과 크기를 바꾸며 speaker.ico는 speaker를 재가공했습니다. [Apache License 2.0](LICENSE.txt)은 이 아이콘에 적용됩니다.
