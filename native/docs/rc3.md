# RC3 설치와 이전 · Install and migrate

0.2.0-rc.3은 Windows와 Linux x86-64용 프리릴리스다. 배포 파일은 [GitHub RC3](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-rc.3)에서 받아 별도 디렉터리에 푼다. 먼저 같은 릴리스의 SHA256SUMS와 받은 파일을 대조한다. 해시 목록은 서명이 아니다. 저장소와 배포 경로도 신뢰할 수 있어야 한다.

| 필요한 작업 | 필요한 파일 |
| --- | --- |
| 기존 앱, 단독 증명, 교차 컴파일 | win64 또는 linux-x64 ZIP의 `native` |
| 프로젝트 전용 도구 발급 | 위 플랫폼 ZIP에 같은 버전의 tools ZIP에서 `native`만 겹치지 않게 복사한다. 발급에는 Python 3.11 이상을 사용한다. |
| 독립 산술 검증과 관측값 비교 | verifiers ZIP. `gyeol-verify`와 `gyeol-recheck`의 지원 범위를 각각 확인한다. |
| 소스에서 다시 빌드 | src와 tools의 `native`를 합친 뒤 검증한 RC2 컴파일러와 소형 시드를 준비한다. |
| 검증 기록 점검 | verification ZIP의 안내와 verification.json, SHA256SUMS를 사용한다. |

## 일반 코드 사용하기

기존 예제는 미인증 개발 모드에서 컴파일한다. 두 예제 모두 ZIP을 푼 뒤 `native`에서 시작한다. 출력은 매번 새 이름을 쓴다.

~~~powershell
.\build\gyeol.exe --version
.\build\gyeol.exe dev check examples\sum.gy --json
.\build\gyeol.exe dev build examples\sum.gy -o build\sum.exe
.\build\sum.exe 99
~~~

~~~sh
./build/gyeol-linux-x64 --version
./build/gyeol-linux-x64 dev check examples/sum.gy --json
./build/gyeol-linux-x64 dev build examples/sum.gy -o build/sum
./build/sum 99
~~~

버전은 `0.2.0-rc.3`이고 합은 `4950`이다. 일반 개발 빌드의 성공 응답은 `{"ok":true,"certified":false,"mode":"development"}`이다. `dev check --fix-suggestions`는 인증 표시가 없는 진단 전용 형식을 유지한다. 프로그램의 표준 출력과 종료 코드만으로 프로젝트 인증을 판단하지 않는다.

## 정책으로 요금 예제 검사하기

검토자가 별도로 승인한 [요금 예제](../examples/certified-bill/bill.gy)의 단가는 17, 기본료는 500이다. 아래 해시는 공개 시험 예제 전용이다. 다른 업무에 이 승인값을 쓰거나 제출된 정책의 해시를 계산해 그대로 승인하지 않는다. 정책은 입력 도메인, 명세, 상수, 표, 호출 관계와 자원 상한을 구현과 독립적으로 명시해야 한다.

작업 예시는 운영자가 관리하는 신뢰할 수 있는 설치 위치를 가정한다. 이 예시에서는 `native/build/bill-tools`를 쓴다. 실제 배포에서는 작성자가 바꿀 수 없는 위치에 설치하고 검증 시 배타적인 작업 폴더를 사용한다. 같은 버전의 도구 ZIP을 합친 뒤 실행한다.

~~~powershell
python -I -B -S bootstrap/certify.py --compiler build/gyeol.exe --policy examples/certified-bill/gyeol.policy.json --approve-sha256 cb15d7906581421d99e7d29471679c789c05b869b88f09bbb309cd5f63c0037b --out build/bill-tools
$cc = (Resolve-Path .\build\bill-tools\gyeol.exe).Path
Push-Location examples\certified-bill
& $cc check bill.gy --json
& $cc build bill.gy -o bill.exe
& $cc verify bill.gy -o bill.exe
.\bill.exe 27 4
Pop-Location
~~~

~~~sh
python3 -I -B -S bootstrap/certify.py --compiler build/gyeol-linux-x64 --policy examples/certified-bill/gyeol.policy.json --approve-sha256 cb15d7906581421d99e7d29471679c789c05b869b88f09bbb309cd5f63c0037b --out build/bill-tools
cc="$PWD/build/bill-tools/gyeol-linux-x64"
(
  set -e
  cd examples/certified-bill
  "$cc" check bill.gy --json
  "$cc" build bill.gy -o bill
  "$cc" verify bill.gy -o bill
  ./bill 27 4
)
~~~

예상 결과는 `955`다. 매 명령이 성공했고 검토자 관리 도구의 `verify`가 `certified:true`, 승인한 정책 해시와 해당 이미지 해시를 반환했는지 확인한다. 출력 옆의 `.gyeol.json`은 재검증에 필요한 기록이다. 이 기록만으로 외부 출처를 인증할 수 없다. 도구를 잃으면 같은 승인 정책과 설치 때의 challenge, 컴파일러와 검증기 버전이 있어야 동일한 변형을 재생할 수 있다. 새 발급에서는 새 난수를 생성한다.

## RC2에서 옮길 때

| 이전 용도 | RC3 사용법 |
| --- | --- |
| 일반 앱 또는 여러 소스 | 명시적인 `dev check`, `dev build`, `dev check-many`, `dev build-many` |
| 기존 산술 증명, 오브젝트와 헤더 내보내기 | `dev proof`, `dev object`, `dev header`와 해당 독립 검사기 |
| Windows에서 바로 실행·시험 | `dev run`, `dev run-text`, `dev test`. Linux는 빌드한 앱을 직접 실행한다. |
| 선택형 작업공간 편집 도구 | `python -IBS project.py --dev verify examples/checkout.json`. verified는 작업공간 시험 결과다. |
| 승인된 단일 파일 | 모든 함수에 @spec, @machine_contract, nmh:data를 선언하고 정책 전용 설치에서 기본 명령을 사용한다. |
| 부트스트랩 | RC2의 `rebuild`, `rebuild-seed`와 [자가 빌드 안내](selfhost.md)를 따른다. 새로 나온 컴파일러는 정책을 발급받기 전까지 인증 명령을 거절한다. |

## 지원 범위와 제한

기본 프로젝트 프로필은 `closed-i64-v1`이다. 성공 응답의 scope는 `closed-scalar-v1`이다. 실제 빌드는 네이티브 호스트에서 시작해 같은 디렉터리의 Gyeol 중개기와 별도 검증기를 호출한다. 발급 뒤 일반 명령에는 Python이 필요 없다. Linux 중개기에는 glibc와 /proc가 필요하다.

| 기능 | 프로젝트 인증 v1 |
| --- | --- |
| Windows/Linux x64, 닫힌 단일 파일 순수 i64 호출 트리 | 지원. main 포함 함수 1~8개, 영향이 있는 입력 1~4개, 최대 65,536조합이다. |
| 승인한 고정 상수와 정적 인덱스 표 | 정책 선언, 실제 계산, 물리 예산과 변형 검사를 통과해야 한다. |
| 동적 LUT, 부동소수점, 재귀, 간접 호출, 일반 분기와 루프, FFI, 여러 파일 | 인증 거절. 기존 단독 검증은 각 프로필 범위에서만 유효하다. |
| 보드용 교차 출력과 UEFI | 개발 경로 전용이다. 이 릴리스에서 해당 기기의 실행이나 인증을 보장하지 않는다. |

중개기가 없으면 `certifier_unavailable`, 정책이 없으면 `policy_missing`, 검증기가 없거나 다르면 `tool_identity`로 거절한다. 거절된 명령을 자동으로 개발 경로에 다시 제출하지 않는다. 미지원 요청, 부족한 증거나 승인되지 않은 변경으로 인증 결과를 얻을 수 없다. 다른 컴파일러 실행 자체를 막는 운영체제 수준의 제한을 제공하지 않는다. [명세와 물리 한도](closed-project.md), [정식 출시 준비](release-readiness.md)를 함께 읽는다.

## English quick reference

Check the platform archive against the release checksums and open its native directory. Use the first example above for existing software. For project certification, add the matching tools overlay and use a policy approved outside the program under review. The metered example pins a public sample only. Run the second example with Python 3.11 or newer for issuance. Keep the compiler, verifier, policy driver and the approved policy digest under reviewer control. Verify the final image and receipt again with that installation. Fresh challenges change the grammar variants. A saved challenge reproduces a previous run.

The hosted default covers one closed tree of pure i64 functions, including main, on Windows and Linux x64. Loops, dynamic lookups, FFI, indirect calls, recursion and floating point are outside this profile. Explicit dev commands keep the older development features available. The diagnostic-only reply and project helper test status are insufficient for certification.

## 개발용 도구와 기존 시험

산술 예제를 개발 모드에서 내보낼 때는 `bootstrap/scalar.py source --dev`, `bootstrap/scalar_proof.py emit --dev`, `bootstrap/portable_scalar.py --dev`를 사용한다. 이 도구의 단독 재검사는 프로젝트 인증과 범위가 다르다. 기본 인증에는 [정책별 도구 설치와 독립 검증](closed-project.md)이 필요하다.

소스 저장소의 `native`에서 기존 시험의 실행 예는 `python -IBS ../.github/scripts/rc3/legacy.py tests/run.py`이다. 이 호환 도구는 기존 개발용 명령에만 `dev`를 명시한다. RC3 출하 검증은 원본 응답과 호환 응답을 함께 기록하고 누락 거절과 인증 판정을 별도로 시험한다.
