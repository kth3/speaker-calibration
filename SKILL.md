---
name: speaker-calibration
description: Windows 스테레오 스피커를 실제 마이크로 측정해 룸 EQ를 설계·검증하거나 Equalizer APO 적용·복구, 스피커 보정 트레이 앱 및 단축키 전환, 좌우 편차, 노브 위치, 동일 음량 잡음을 비교할 때 사용한다. Use for Windows speaker calibration, room EQ and hiss diagnosis, not headphone preset lookup.
---

# Speaker Calibration

사용자가 말한 목표에 필요한 단계만 실행한다. 측정·보정 요청은 실제 결과까지 진행하고, 설명이나 스킬 점검만 요청했다면 소리를 재생하거나 마이크를 열지 않는다. 이미 알려진 장치·허가를 다시 묻지 않는다. 노브 이동처럼 물리 조작이 필요하면 한 위치씩 안내하고 완료 답을 받은 뒤 측정한다.

## 실행 준비

이 파일의 폴더를 `$skill`로 두고, 사용자 작업 폴더에 별도 세션을 만든다. PowerShell 예시에서 `$py`와 `$cli`는 이후에도 같은 경로를 쓴다. 셸이 바뀌면 변수를 다시 정의한다.

```powershell
$py = Join-Path $PWD '.speaker-venv\Scripts\python.exe'
$cli = Join-Path $skill 'scripts\calibrate.py'
if (!(Test-Path $py)) { python -m venv .speaker-venv }
& $py -m pip install -r (Join-Path $skill 'requirements.txt')
& $py $cli devices
```

- 지원 범위: Windows 10/11, Python 3.11–3.13, 48 kHz WASAPI 스테레오 기본 멀티미디어 출력, 독립된 마이크. 실행이 처음이거나 의존성이 바뀐 경우에만 설치한다. 오프라인 점검은 `demo 새폴더`로 한다.
- 매번 devices가 반환한 **번호-해시 키**와 실제 이름을 확인한다. `$mic`, `$sp`에 해당 키 문자열을 지정한다. 모니터/USB/내장 잭을 혼동하지 않는다. 기본 출력이 목적 장치와 다르면 먼저 경로를 해결한다. 출력이 헤드폰이거나 불명확하면 재생하지 않는다.
- 마이크는 귀 높이 중앙에 고정하고 입력 감도·방 배치·음량을 기록한다. 재생 직전에 시간과 기준음을 알리고 작은 음량에서 시작한다. 스피커 앞에서 큰 소리를 갑자기 내지 않는다. 다른 미디어는 멈춘다. Windows 음량을 바꾸는 실험은 원래 값을 기록한다.
- 스피커 **출력은 공유**, 녹음만 기본 독점이다. 장치의 고유 채널 수가 2라면 `--channels 2 --mic-channel 1`로 시작한다. 녹음 독점 사용 중 오류가 나면 채널 수·48 kHz·다른 앱 점유를 확인한다. `--shared`는 명시적 대안이며, 처리 방식이 달라지면 기준도 다시 잰다. 독점 모드도 하드웨어 AGC 해제 보장은 없다.

## 측정 → 후보 → 검증

아래 이름은 예시다. 기존 폴더나 보고서를 덮어쓰지 말고 실행마다 고유한 이름을 쓴다. 각 명령의 종료 코드와 결과를 확인하고 실패 시 다음 단계를 실행하지 않는다.

```powershell
$io = @('--mic',$mic,'--speaker',$sp,'--channels','2','--play')
& $py $cli measure before @io
& $py $cli plan before
& $py $cli compare before --plan before/plan.json --out prediction
```

- 약 31초, 좌·우 두 번씩 로그 스윕. `--peak -36`처럼 낮게 시작 가능(기본 -30 dBFS). 소리가 없거나 중간에 잘리거나 반복 차이가 크면 경로·노이즈 게이트·자동 입력 보정·실내 움직임부터 확인한다. 잘못된 측정에 필터를 맞추지 않는다.
- session.json은 설정·레벨 요약, bands.csv는 1/3옥타브 상대 dB와 반복 차이, response.npz는 좌우 전력 응답이다. 원음은 저장하지 않는다. mid_db는 **동일 경로의 차이용 내부 지표**이지 dB SPL이 아니다. 250 Hz–2 kHz 평균을 기준으로 보고, 차이가 2 dB 이상인 반복 대역은 재확인한다.
- plan은 현재 응답 **위에 추가할** 필터 초안이다. 71–280 Hz에서 양옆 한 옥타브의 중앙값보다 솟은 봉우리만 채널당 최대 3개, 각 6 dB까지 감쇠한다. 봉우리나 필터가 걸친 대역의 반복 차이가 1.5 dB 이상이면 제외한다. 저역 전체가 고르게 높거나 폭이 한 옥타브쯤 되면 봉우리로 보지 않으므로 배치나 스피커의 저역 조절부터 확인한다. 1/6옥타브로 평활하므로 그보다 훨씬 좁은 공진은 실제보다 작게 보인다. 6 dB로 부족한 공진은 아래처럼 필터를 직접 조정한다. 빈 목록도 정상이다. 불안정한 딥은 무리하게 올리지 말고 배치·청취 위치를 바꿔 비교한다. 미교정 마이크로 고역을 평탄화하지 않는다. 측정한 좌우 차이를 곧바로 앰프 불량으로 단정하지 않는다.
- 필요하면 plan.json의 filters를 [채널 ALL/L/R, 중심 Hz, Gain dB, Q]로 조정하고 preamp를 설정한 뒤 다시 예측한다. 예측은 필터를 주파수별로 합성한 후 대역 평균을 낸다. 기존 EQ·다른 효과의 헤드룸은 별도로 확인한다. 장치 ID·기준 해시는 바꾸지 않는다.

## Equalizer APO

기본 설치 경로의 config.txt용이다. 미설치 또는 대상이 등록되지 않은 경우 [공식 설치 안내](https://sourceforge.net/p/equalizerapo/wiki/Documentation/)에 따라 Device Selector에서 지정 출력만 등록한다. 오디오 서비스 재시작 등은 실제 요청 범위에서만 진행한다. 등록으로 경로나 설정이 바뀌면 기준부터 다시 측정한다. 복잡한 Include·Stage·조건식·Peace 자동 관리가 있으면 실제 최종 체인과 충돌을 점검한다. 이 도구는 다른 파일까지 해시하지 않는다.

```powershell
& $py $cli apply before/plan.json
& $py $cli apply before/plan.json --commit
& $py $cli measure after @io
& $py $cli compare before --after after --plan before/plan.json --out verified
```

- 첫 줄은 미리보기다. 실제 적용이 요청된 경우에만 변경 내용을 확인하고 --commit을 사용한다. 관리자 권한이 필요할 수 있다. 기존 설정을 보존하고 끝에 해당 장치용 블록만 추가한다. 기존 설정은 같은 폴더의 speaker-before-해시.bak에 남는다. **적용한 plan.json을 수정하지 않고 보관**한다.
- 파일 일치와 실제 적용은 다르다. measurement 경로·음량·노브를 유지한 채 재측정하고 comparison.csv와 response.svg에서 검증한다. Before의 중역 기준을 공통 사용하고 Predicted와 Measured에서 계획된 프리앰프 변화만 제거한다. 전체 음량 변화는 콘솔의 Mid change에서 확인한다. `--plan`과 `--after`를 함께 쓰면 계획이 ON이고 Windows 음량이 같다고 확인될 때만 비교한다. OFF, 다른 설정 변경, 기록 누락은 이유를 알리고 중단한다. 예전 세션은 적용 전 백업이 있어야 확인되며, 확인할 수 없으면 `--plan` 없이 비교하고 검증이라고 하지 않는다. 기준 측정 때 APO 설정이 없었다면 검증할 수 없으므로 설치 후 기준부터 다시 잰다. 측정 중에는 config.txt 수정 시각과 Windows 음량·음소거를 약 0.5초마다 확인하고 변경이 감지되면 중단한다. 검사 사이에 바꿨다가 되돌린 음량, 수정 시각이 보존된 편집, Include한 다른 파일의 변경은 놓칠 수 있다. 효과가 없으면 등록·공유 출력·향상 기능·다른 EQ를 점검한다. 필터를 중복 적용하지 않는다.
- 되돌릴 때는 `restore before/plan.json` 미리보기 후 같은 명령에 `--commit`을 붙인다. 후속 편집이 있으면 덮어쓰지 않는다. 재설계 시 원본 복귀 후 새 계획으로 한 번만 적용한다. 포트·위치 등 물리 조건이 바뀌면 새 기준이 필요하다.

## 선택 기능: Windows 트레이 앱

상주 앱이나 EQ 전환 단축키를 요청하면 [tray/README.md](tray/README.md)를 참고한다. 적용·검증한 실제 계획으로 `& $py "$skill/tray/build.py" before/plan.json --out "$env:LOCALAPPDATA/SpeakerCalibration/ErisEQ-rust.exe"`를 실행한다. 기존 실행 파일, 시작프로그램, 시스템 설정은 빌드만으로 변경되지 않는다. OFF는 관리 블록을 주석 처리한 상태이므로 재측정 비교 시 ON을 확인하고, 새 기준 측정 전에는 앱을 종료한 뒤 원래 계획으로 restore한다.

## 노브·잡음·배치 실험

- 같은 신호의 measure를 노브 위치별로 실행한다. 볼륨 편차는 Windows 볼륨 고정, 잡음 비교는 실제 재생 음량 고정이다. 좌우를 각자 0 dB로 정렬하지 않는다. 처음 위치로 돌아와 재현성도 확인한다.
- 잡음은 measure에 `--hiss`를 붙인다(약 44초, 끝에 저레벨 41 Hz 파일럿). 첫 측정 대비 mid_db가 3 dB 작으면 같은 조건에 `--offset 3`으로 재측정한다. 기존 offset이 있으면 차이만큼 가산한다. ±0.3 dB 안으로 맞추고 Windows 볼륨 복구를 확인한다. offset은 다른 앱에도 영향을 주고 강제 종료 시 자동 복구가 안 될 수 있다.
- 전원 OFF 상태는 `ambient off --mic $mic --channels 2`처럼 같은 마이크 조건으로 13초 측정한다. 이때 재생하지 않는다. `diagnostics ref low off --out summary.csv`로 비교한다. L−R 양수는 왼쪽 우세(250 Hz–4 kHz), Mid는 250 Hz–2 kHz. noise는 대역별 1초 구간의 P10·중앙값·P90 dBFS다. OFF 배경과 겹치면 잡음 차이를 검출하지 못한 것이지 잡음이 없다는 뜻이 아니다.
- 배치나 포트 비교는 한 번에 한 조건만 바꾸고 `compare before --after moved --out placement`로 확인한다. 제조사가 금지한 물리 개조를 권하지 않는다. 결론에는 실측·예측·미검증을 구분하고 설정, 보고서 경로, 복구 방법을 남긴다.
