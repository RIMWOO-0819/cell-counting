# 판정 파일 규격

프로젝트는 `schema_version: 1`, 판정 기준은 `criteria_version: "2026-12-07"`이다. 좌표는 **EXIF 회전이 적용된 원본**의 왼쪽 위 `(0, 0)`을 기준으로 한다. 검토 PNG의 표시 좌표를 그대로 원본 좌표로 사용하지 않는다. ROI 이미지의 원본 시작점은 번호 사진 상단에 표시되며 확대율은 2배다.

`review-template`으로 현재 프로젝트 상태에 연결된 판정 파일을 만든다. `source_sha256` 또는 `base_state_sha256`이 달라지면 적용을 거부한다. 재검토할 때는 새 템플릿을 만든다.

```json
{
  "schema_version": 1,
  "criteria_version": "2026-12-07",
  "images": [
    {
      "filename": "24h Example-1-1.jpg",
      "source_sha256": "템플릿의 값을 유지",
      "base_state_sha256": "템플릿의 값을 유지",
      "roi": [[100, 200], [600, 200], [600, 700], [100, 700]],
      "decisions": [
        {
          "id": "C0001",
          "status": "clear",
          "reason": "어둡지만 독립적인 둥근 몸체가 식별됨.",
          "visually_reviewed": true
        },
        {
          "id": "C0002",
          "status": "excluded",
          "reason": "C0001과 같은 몸체의 가장자리이며 별도 몸체가 아님.",
          "visually_reviewed": true
        },
        {
          "id": "C0003",
          "status": "uncertain",
          "reason": "퍼진 점에서 독립적인 몸체를 구별할 수 없음.",
          "visually_reviewed": true
        }
      ],
      "manual_additions": [
        {
          "id": "M0001",
          "x": 103,
          "y": 450,
          "status": "boundary",
          "reason": "원본에서 몸체가 왼쪽 경계와 겹치는 것을 확인함.",
          "visually_reviewed": true,
          "edge_contact_confirmed": true
        }
      ],
      "review": {
        "roi": true,
        "full_roi": true,
        "unmarked": true,
        "duplicates": true,
        "boundary": true
      }
    }
  ]
}
```

템플릿에는 모든 후보가 들어 있다. 위 예시의 가상 좌표나 해시 문자열을 실제 템플릿에 복사하지 않는다. 검토한 이미지의 패치만 남겨 부분 적용할 수 있다. `decisions`에는 기존 ID를 쓰며 `x`, `y`를 함께 넣어 실제 몸체 중심으로 위치를 바로잡을 수 있다. `manual_additions`는 이미지 안에서 중복되지 않는 새 ID를 사용한다.

| 상태 | 최종 계수 | 의미 |
|---|---|---|
| candidate | 불가 | 자동 검출 제안이며 아직 판정하지 않음 |
| clear | 포함 | ROI 안에서 식별한 독립 몸체 |
| boundary | 포함 | 실제 몸체의 외곽 경계 접촉을 확인함 |
| uncertain | 제외 | 독립 몸체·추가 몸체·경계 접촉이 해결되지 않음 |
| excluded | 제외 | 중복, 격자/잔해, 또는 완전히 바깥인 몸체 등 사유를 명시함 |

`boundary`는 `edge_contact_confirmed: true`가 필요하다. 점의 중심이 ROI 안/밖에 있다는 사실만으로 몸체 접촉을 자동 판정하지 않는다. 중심이 밖인 `clear`는 최종 검증을 통과할 수 없다. 실제 몸체를 보고 `boundary`, `uncertain`, `excluded` 중 올바른 상태로 판정한다.

가까운 점은 검증 경고로 표시한다. 출아한 두 몸체일 수 있으므로 거리 기준으로 자동 합치지 않는다. 자동 검출의 밝기/크기/거리 조건은 검토 후보 생성용이다. 격자선 위를 포함한 **무표시 영역 전체를 별도로 훑고**, 검출되지 않은 식별 가능한 몸체는 수동 추가한다.

ROI는 중앙의 완전한 작은 격자 4×4 구역이며 바깥 삼중선의 가운데 선을 기준으로 한다. 꼭짓점은 왼쪽 위 → 오른쪽 위 → 오른쪽 아래 → 왼쪽 아래 순서다. 자동 ROI가 없거나 틀리면 `roi`를 고친 판정 파일을 먼저 적용하고 `propose`와 `review-template`을 다시 실행한다. 기존 개체는 조용히 삭제하거나 다시 번호 매기지 않는다.

다섯 확인란은 실제 검토 완료를 뜻한다. 프로그램이 사진을 대신 확인했다는 표시가 아니다. 모두 확인했더라도 미검토 후보·빈 사유·변경된 원본·불완전한 표본 구성이 있으면 최종 출력은 거부된다. 이후 ROI·개체·실험 메타데이터를 직접 수정하면 상태 해시가 달라져 재검토가 필요하다.
