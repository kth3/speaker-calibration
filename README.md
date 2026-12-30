# Speaker Calibration · Codex Skill

Windows PC에서 보유한 마이크와 스피커로 **어느 주파수가 얼마나 튀는지, 보정한 뒤 실제로 달라졌는지** 확인하는 한국어 Codex 스킬입니다. 스피커 교체나 책상 이동 후에도 기기별로 다시 측정할 수 있습니다. 특정 제품의 EQ 값을 배포하지 않습니다.

> “$speaker-calibration 지금 쓰는 스피커를 측정하고 저역이 부풀어 있는지 봐줘. 먼저 예상 그래프를 보여줘.”
>
> “$speaker-calibration 전면 볼륨을 낮추면 오른쪽이 작아지는지 비교해 줘. 노브는 내가 움직일게.”
>
> “$speaker-calibration 재생 음량을 맞춰 잡음을 비교하고, 전원을 껐을 때와 구분되는지도 알려줘.”

## 다른 PC에 설치

Windows 10/11 x64, Python 3.11–3.13, 로컬 PowerShell을 실행할 수 있는 Codex 환경을 권장합니다. ZIP을 풀고 **SKILL.md가 있는 폴더에서** 다음을 실행하세요. 이미 설치한 폴더를 덮어쓰지 않습니다.

```powershell
$homeDir = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$dest = Join-Path $homeDir 'skills\speaker-calibration'
if (Test-Path $dest) { throw "기존 설치 확인: $dest" }
New-Item -ItemType Directory -Path $dest -Force | Out-Null
Copy-Item -Path SKILL.md,requirements.txt,scripts,agents,tray -Destination $dest -Recurse
```

Codex에서 새 대화를 열고 위와 같이 호출합니다. 목록이 갱신되지 않으면 앱을 재시작하세요. 의존성은 첫 사용 시 작업 폴더의 가상환경에 설치합니다. 분석·측정은 APO 없이 가능하고 실제 시스템 EQ 변경에만 [Equalizer APO](https://sourceforge.net/projects/equalizerapo/) 설치와 대상 장치 등록이 필요합니다.

## 소리 없이 먼저 확인

저장소 루트에서 실행합니다. 합성된 130 Hz 공진과 좌우 편차를 분석하고 예측 그래프를 만듭니다. 이 단계는 실제 재생·녹음·시스템 EQ 변경을 하지 않습니다. 같은 이름의 데모가 있다면 새 경로를 지정하세요.

```powershell
python -m venv .speaker-venv
$py = '.\.speaker-venv\Scripts\python.exe'
& $py -m pip install -r requirements.txt
& $py -m unittest discover -s tests -v
& $py scripts/calibrate.py demo runs/demo
& $py scripts/calibrate.py devices
```

- [합성 예시 그래프](examples/prediction.svg) · 주황색은 예측이며 재측정 결과가 아닙니다.
- [작업 순서와 명령 예시](SKILL.md) · 개별 옵션은 `python scripts/calibrate.py measure --help` 등으로 확인합니다.
- 세션은 runs/ 아래에 저장하세요. 결과에는 장치명과 ID, 음량, 파일 해시가 있을 수 있습니다. 원본 마이크 신호는 메모리에서만 처리합니다. 분석 스크립트에는 네트워크 전송 코드가 없습니다. Codex 대화에 표시하는 결과는 사용하는 서비스의 데이터 처리 설정을 따릅니다.

## 무엇을 판단할 수 있나

| 질문 | 측정·계산 | 한계 |
|---|---|---|
| 저음의 특정 음만 큰가? | 53 Hz–15.5 kHz 좌우 스윕 2회씩, 63 Hz–12.5 kHz 대역 보고 | 마이크와 공간이 포함된 한 지점의 상대 응답 |
| 더 나은 EQ인가? | 좌우 필터 초안 → 예측 → 실제 재측정 오차 CSV·SVG | 자동 초안은 71–280 Hz 피크를 6 dB까지 감쇠하는 데 한정. 최적해 보장 없음 |
| 볼륨을 내리면 좌우 차이가 커지나? | 기준 위치 대비 좌우 레벨 변화, 시작 위치 복귀 검사 | 좌우 차이 자체만으로 기기 불량 판정 불가 |
| 화이트 노이즈가 줄었나? | 실재생 음량을 맞춘 뒤 11초 구간의 잡음 통계와 전원 OFF 비교 | dBFS는 음압이 아님. 배경 소음에 묻히면 판정 보류 |

## 적용과 복구

- 기본 멀티미디어 출력과 WASAPI 장치명이 일치하는 48 kHz 스테레오 경로를 사용합니다. ASIO, 독점 재생, 다채널, 커스텀 APO 설치 경로는 대상이 아닙니다. 독점 녹음이 안 되면 입력 채널 수부터 확인하세요.
- 재생은 낮은 음량에서 시작합니다. 음량 보상은 요청한 실험에서만 사용합니다. 강제 종료 시 Windows 음량을 확인하세요.
- apply와 restore는 기본이 미리보기입니다. 적용 시 config.txt 원본 백업과 내용 해시를 확인합니다. 기존 필터를 삭제하지 않고 대상 장치 설정을 **추가**합니다. 같은 계획을 추가로 또 적용하지 않습니다. 기존 필터가 만드는 전체 최대 이득은 별도 확인하세요.
- 적용에 사용한 plan.json을 보관하세요. 되돌리려면 같은 파일로 `restore runs/before/plan.json`을 미리 본 뒤 `--commit`을 붙입니다. 적용 후 외부 편집이 있으면 자동 복구를 중단합니다. 그때는 백업과 비교해 변경분을 보존하세요.
- 관리자 권한이 필요할 수 있습니다. 다른 PC의 설정 파일이나 녹음 데이터를 이 저장소에 넣을 필요가 없습니다.

## 선택 기능 · Eris EQ 트레이 앱

![다크 테마 메뉴와 스피커·이어폰 상태 알림](examples/tray.png)

스피커에 이어폰을 연결할 때 **Ctrl+Alt+E**로 이 스킬이 추가한 보정만 전환합니다. 이전부터 쓰던 다른 EQ는 유지합니다. 적용된 계획으로 PC별 실행 파일을 만들며, 스킬을 복사해도 앱이 자동으로 설치되거나 실행되지 않습니다.

[빌드·사용·복구 방법](tray/README.md) · [Rust 소스](tray/native/src/main.rs) · [아이콘 라이선스](tray/LICENSE.txt)

## 검증 범위

합성 신호, 가상 입출력, 임시 설정 파일 및 과거 실측 데이터 재분석으로 검증한 도구입니다. 실측 녹음은 포함하지 않습니다. 모든 사운드 드라이버 조합에서 실시간 동작이 검증된 것은 아닙니다.


## 개선안 공유

버그나 측정 결과의 이상은 [Issues](https://github.com/kth3/speaker-calibration/issues)에, 코드 개선은 이 저장소를 포크한 뒤 [Pull Request](https://github.com/kth3/speaker-calibration/compare)로 보내 주세요. 변경 이유와 재현 방법, 테스트 결과를 함께 적어 주세요. 녹음 원본, 장치 ID, 개인 경로, 실제 설정 파일과 PC별 실행 파일은 제외해 주세요.

## 라이선스

직접 작성한 코드와 문서는 [Mozilla Public License 2.0](LICENSE)을 따릅니다. 적용 대상 파일을 수정해 배포할 때는 해당 소스를 MPL 2.0으로 수령자가 받을 수 있게 하고 그 방법을 안내하세요. 원본 저장소로 개선안을 보내는 것은 선택 사항입니다.

[Google Material Icons와 파생 아이콘](tray/README.md#아이콘)은 [Apache License 2.0](tray/LICENSE.txt)을 따릅니다. Equalizer APO와 외부 의존성은 각자의 라이선스를 따릅니다.
