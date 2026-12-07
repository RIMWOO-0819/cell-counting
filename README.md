# Cell Counting

명령어로 실행하는 현미경 세포 계수 프로그램. **밝기와 관계없이 식별되는 독립적인 세포 몸체를 포함**하고, 검토한 개체 좌표에서 Excel·CSV·JSON 결과를 재현한다.

자동 검출은 후보 제안이다. 최종 계수에는 원본을 보고 확정한 판정이 필요하다. 밝은 중심·halo·날카로운 윤곽을 필수로 하지 않는다. 검출되지 않은 몸체도 무표시 영역 검토에서 추가한다.

## 설치

Python 3.11 이상. 아래는 Windows PowerShell 예시이며 가상환경 활성화는 필요 없다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e . -c requirements.lock
.\.venv\Scripts\python.exe -m cell_counting --version
```

macOS/Linux에서는 `.venv/bin/python`을 사용한다. Codex 전용 런타임, Excel 설치, API 키 또는 GPU에 의존하지 않는다. 검증한 의존성 버전은 `requirements.lock`에 고정했다.

## 표준 실행 순서

이미지는 한 시점씩 별도 프로젝트로 처리한다. 파일명은 `24h Example-1-1.jpg`처럼 **시점h 균주-배양번호-패널번호** 형식이다. JPEG/PNG/TIFF와 과거의 `.jpg.jpg` 확장자를 지원한다. 원본은 수정하지 않는다.

### 1. 후보 준비

```powershell
.\.venv\Scripts\python.exe -m cell_counting prepare "data\photos24h" "data\24h\project.json" --dilution 100
.\.venv\Scripts\python.exe -m cell_counting render "data\24h\project.json" --output "data\24h\review"
```

`--dilution`은 실제 촬영 시 희석배수다. 추가 희석이 없으면 `1`을 명시한다. 원수치에는 곱하지 않는다.

- `project.json`: 원본 SHA-256, EXIF 방향을 적용한 좌표, ROI, 후보와 판정 상태.
- `project.review.json`: 이 프로젝트 상태에 연결된 검토 템플릿.
- `review/`: 전체 위치, 무표시 ROI, 번호 ROI, 원본 픽셀 확대본.

2252×4000 크기의 EXIF 정방향 이미지에는 기존 촬영 조건에 맞춘 자동 ROI 제안을 사용한다. 반드시 실제 중앙 4×4 구역인지 확인한다. 다른 크기이거나 제안이 틀리면 ROI를 직접 지정한다. `--roi-json`으로 `{"파일명": [[x,y], [x,y], [x,y], [x,y]]}` 형식의 좌표 파일을 줄 수도 있다.

### 2. 원본 검토와 판정 적용

`project.review.json`을 편집해 후보마다 `clear / boundary / uncertain / excluded`와 사유를 기록한다. 무표시 영역에서 찾은 독립 몸체는 새 ID로 추가한다. 다섯 검토 단계를 실제로 마친 뒤 해당 확인란을 `true`로 바꾼다.

```powershell
.\.venv\Scripts\python.exe -m cell_counting apply-review "data\24h\project.json" "data\24h\project.review.json"
.\.venv\Scripts\python.exe -m cell_counting render "data\24h\project.json" --output "data\24h\review"
.\.venv\Scripts\python.exe -m cell_counting validate "data\24h\project.json" --final
```

최종 번호 사진도 다시 대조한다. 추가 수정이 필요하면 `review-template`으로 새 판정 파일을 만든다. ROI를 먼저 수정한 경우 `propose`로 새 구역의 후보를 추가할 수 있다. 기존 ID와 판정은 삭제하거나 다시 번호 매기지 않는다.

```powershell
.\.venv\Scripts\python.exe -m cell_counting propose "data\24h\project.json"
.\.venv\Scripts\python.exe -m cell_counting review-template "data\24h\project.json" "data\24h\review2.json"
```

판정 파일의 상세 형식과 경계·출아 처리: [docs/review-format.md](docs/review-format.md)

### 3. 최종 출력

```powershell
.\.venv\Scripts\python.exe -m cell_counting export "data\24h\project.json" --output "outputs\24h-run001"
```

| 파일 | 내용 |
|---|---|
| `cell_counting.xlsx` | 개체 분류 → 패널 계수 → 배양 평균·표본 SD가 수식으로 연결된 Excel 및 편집 가능한 차트 |
| `counts.csv` | 이미지별 계수, uncertain 수, 희석배수 |
| `cells.csv` | 개체별 ID, 원본 좌표, 분류, 사유 |
| `summary.csv` | 세 독립 배양의 평균과 표본 SD |
| `audit.json` | 최종 프로젝트, 원본 해시, 판정 변경 이력 |
| `criteria.json` | 적용한 판정 기준 버전 |
| `manifest.json` | 합계, 검증 결과, 출력 파일 해시 |
| `evidence/` | 원본 위치·무표시 ROI·번호 사진·개체 확대본 |

이전 결과 폴더는 덮어쓰지 않는다. 실패한 출력은 `.partial-*` 폴더에 남고 최종 결과로 취급하지 않는다. CSV 텍스트는 Excel에서 수식으로 실행되지 않도록 처리한다.

## 고정 판정 기준

기준 버전: **2026-12-07**. [정식 기준 파일](src/cell_counting/criteria.json)

- 식별되는 독립 몸체는 밝거나 어두운 정도와 관계없이 포함한다. 흐린 가장자리도 허용한다.
- 한 몸체 안의 여러 밝은 점·어두운 점·액포를 여러 세포로 나누지 않는다. 독립적으로 구별되는 출아 몸체만 따로 센다.
- 중앙의 완전한 작은 격자 4×4를 사용한다. 바깥 삼중선의 가운데 선을 기준으로, **네 변 중 어느 변이든 실제 몸체가 닿거나 겹치면 포함**한다. 완전히 바깥인 몸체는 제외하고 내부 선에서는 중복하지 않는다.
- 퍼진 점, 해결되지 않은 추가 몸체, 불확실한 경계 접촉은 `uncertain`으로 남겨 계수에서 제외한다.
- 모든 균주에 같은 기준을 적용한다. 실제 보정 참고 이미지는 로컬에서 관리한다.
- 독립 배양 1·2·3 × 각 패널 1·2를 최종 출력의 표본 구성으로 검증한다. 두 패널의 평균이 배양값이며 표본 SD는 세 배양값 사이에서 계산한다.

검증되지 않은 후보, 비어 있는 사유, 수정된 원본, 중복 ID, 미완료 검토, 바뀐 검토 상태, 불완전한 표본 구성 또는 서로 다른 희석배수가 있으면 최종 출력을 거부한다. 가까운 점은 경고만 표시하며 출아 몸체를 자동으로 합치지 않는다.

## 기존 결과 가져오기

기존 per-image JSON의 `points`, `roi_polygon_display`, `count`, `uncertain_count`를 읽어 ID·좌표·분류와 원본 해시를 보존한다. 합계가 개체 기록과 맞지 않으면 거부한다.

```powershell
.\.venv\Scripts\python.exe -m cell_counting import-legacy "data\prior-final.json" "data\imported\project.json" --images "data\original-images" --dilution 1 --accept-reviewed
```

`--accept-reviewed`는 이전의 완료된 시각 검토 기록을 명시적으로 이어받는 옵션이다. 이전 파일의 개체 검토, ROI 검토, 최종 번호 사진 검토 완료 정보가 필요하다. 이 정보가 없는 자료는 초안으로 가져와 새로 검토한다. 이전 파일에 희석 정보가 없으면 `--dilution`을 명시해야 한다. 기존에 검토한 개체의 빈 사유는 이전 확정 분류를 그대로 가져왔다는 문구로 기록하며 새 판정으로 바꾸지 않는다.

## 개발과 검증

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]" -c requirements-dev.lock
.\.venv\Scripts\python.exe -m pytest -q
```

검증 범위: 밝고 어두운 후보 제안, EXIF 좌표, 수동 누락 추가, 근접 출아 보존, 몸체 경계 접촉, 미검토 출력 차단, 원본/검토 상태 변경, 표본 구성, 희석배수, 원수치 합계·표본 SD, 기존 결과 가져오기, Excel 수식·캐시·차트, 0개 계수, 결과 덮어쓰기 방지. GitHub Actions에서 Windows/Linux와 Python 3.11/3.12를 검사한다.

원본 실험 이미지, 실제 판정 파일, Excel과 검증 데이터는 저장소에 포함하지 않는다. 로컬 `data/`, `outputs/`, `local_validation/`과 이미지·Excel 파일은 Git에서 제외한다. 정적 사진으로 생존 여부나 초점 원인을 확정하지 않으며, 챔버 물리 치수 없이 cells/mL로 변환하거나 유의성을 검정하지 않는다.
