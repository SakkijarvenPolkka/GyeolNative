# 검증이 필요한 정수 프로젝트

이 문서는 결 `0.2.0`에 적용된다. [설치와 이전 안내](rc4.md)를 먼저 읽는다. 기본 `check`, `build`, `object`, `header`, `proof`, `verify`는 설치된 프로젝트 정책을 사용한다. 어떤 단계가 실패해도 개발 모드로 자동 전환하지 않는다.

## 먼저 사용할 명령

운영자가 검토한 정책 전용 도구 폴더에 컴파일러, `gyeol-cert`, `gyeol-verify` 세 실행 파일이 있어야 한다. Windows에서는 이름에 `.exe`가 붙는다. 예시의 절대 경로는 운영자가 설치한 도구 위치로 바꾼다. 작업 디렉터리는 `examples/certified-bill`의 새 사본이다. 매번 새 출력 이름을 쓴다.

~~~powershell
$cc = 'C:\trusted\meter\gyeol.exe'
& $cc check bill.gy --json
& $cc build bill.gy -o bill.exe --incremental bill.gic
& $cc verify bill.gy -o bill.exe
.\bill.exe 27 4
& $cc proof bill.gy -o claims.json
& $cc object bill.gy -o fees.obj
& $cc header bill.gy -o fees.h
& $cc verify bill.gy -o fees.obj --artifact object
& $cc verify bill.gy -o fees.h --artifact header
& $cc verify bill.gy -o claims.json --artifact proof
& 'C:\trusted\meter\gyeol-verify.exe' claims.json --object fees.obj
~~~

~~~sh
cc=/opt/trusted/meter/gyeol-linux-x64
"$cc" check bill.gy --json
"$cc" build bill.gy -o bill --incremental bill.gic
"$cc" verify bill.gy -o bill
./bill 27 4
"$cc" proof bill.gy -o claims.json
"$cc" object bill.gy -o fees.o
"$cc" header bill.gy -o fees.h
"$cc" verify bill.gy -o fees.o --artifact object
"$cc" verify bill.gy -o fees.h --artifact header
"$cc" verify bill.gy -o claims.json --artifact proof
/opt/trusted/meter/gyeol-verify claims.json --object fees.o
~~~

요금은 기본료 500에 사용량 27의 단가 17을 합산한 뒤 할인 4를 빼서 955가 된다. 각 내보내기에는 같은 검증 기록이 붙는다. 마지막 독립 명령은 객체의 산술 증명만 다시 검사한다. 실행 파일 검사는 원본 소스와 `IMAGE.gyeol.json`을 함께 두고 `verify FILE -o IMAGE`로 한다. `check`도 임시 실행 파일까지 검사한 후 공개 출력 없이 끝난다.

## 누가 무엇을 정하는가

정책 검토자는 구현과 별개로 의도, 입력 정의역, 허용된 상수와 표, 호출 관계와 물리 한도를 결정한다. 정책에는 모든 함수와 논리적 `main`을 의존 순서로 적는다. v1 JSON 예제는 `examples/certified-bill/gyeol.policy.json` 및 `examples/certified-parcel/gyeol.policy.json`에서 확인할 수 있다. 구현을 읽어 정답 식을 복사하는 코드나 자동 승인 기능은 없다. [v2 명시 참조와 이전 절차](rc4.md#정책-버전의-선택과-이전)도 함께 확인한다.

오프라인 ZIP 하나를 사용하거나 플랫폼 ZIP과 같은 버전의 도구 ZIP을 합친 뒤 아래의 Python 명령부터 실행한다. 소스에서 시작할 때는 아래처럼 공개 RC3 컴파일러로 0.2.0을 재빌드한다. Python은 설치 및 시험에만 사용한다. 이미 설치된 도구의 일반 인증 명령은 자체 실행 파일과 운영체제만 사용한다. Linux 호스트의 중개기는 glibc와 마운트된 `/proc`가 필요하다. Windows에서는 PowerShell의 실행 파일 경로와 확장자를 사용한다.

~~~sh
# native/ 에서 실행한다. 기존 실행 파일을 덮어쓰지 않는다.
mkdir -p build
/path/to/rc3/gyeol-linux-x64 rebuild -o build/gyeol-linux-x64
python3 -I -B -S bootstrap/certify.py --compiler build/gyeol-linux-x64 \
  --policy examples/certified-bill/gyeol.policy.json \
  --approve-sha256 cb15d7906581421d99e7d29471679c789c05b869b88f09bbb309cd5f63c0037b \
  --out build/trusted-bill
~~~

~~~powershell
New-Item -ItemType Directory -Force -Path build
& 'C:\rc3\gyeol.exe' rebuild -o build\gyeol.exe
python -I -B -S bootstrap/certify.py --compiler build\gyeol.exe --policy examples/certified-bill/gyeol.policy.json --approve-sha256 cb15d7906581421d99e7d29471679c789c05b869b88f09bbb309cd5f63c0037b --out build\trusted-bill
~~~

위 해시는 이 요금 예제 전용이다. 배송비 예제의 독립 정책 해시는 `25c2d9c1db73bc4b5e4486eca3b17f761e268fd25e8b16f2ecbdce53f07bfc7c`다. 다른 정책은 검토자가 별도로 승인한 전체 바이트의 SHA-256을 받아야 한다. 빌드 대상 디렉터리의 해시를 자동으로 승인값에 넣지 않는다. 운영자는 설치 디렉터리를 프로젝트 작성자가 교체할 수 없는 위치에 보관하고, `installation.json`의 세 바이너리 해시와 원 승인값을 독립적으로 보관한다. 교차 설치에는 같은 세대의 재빌드로 만든 `--target-compiler`와 `--target`을 지정한다. `--challenge`는 이전 시험 재현 전용이다. 새 홀드아웃을 뽑을 때 생략한다.

세 실행 파일과 운영체제, 런타임, 로더, 작업 디렉터리의 배타적 사용이 신뢰 경계다. 정책 중개기는 실행 중인 모듈의 형제 경로에서만 컴파일러와 독립 검증기를 찾고 두 파일의 크기와 해시를 검사한다. 프로젝트로부터 실행 명령, 검증기 경로, 참조 실행 파일, 심벌 맵 또는 승인값을 받지 않는다. 프로젝트 파일과 결과를 동시에 바꾸는 적대적 로컬 사용자를 격리하는 샌드박스나 전자서명은 제공하지 않는다. 임의의 설치에서 만들어진 JSON이나 `certified:true`만 신뢰하지 않는다. 보관된 검토자 설치에서 원본과 실행 파일을 다시 검증한다.

## 허용 범위

* 한 개의 상대 경로 `.gy` 파일과 현재 디렉터리의 `gyeol.policy.json`을 사용한다. 두 파일은 각각 64 KiB 이하이다. 정책 버전은 1 또는 2, 개정 번호는 1 이상의 정수다. 정책을 바꾸면 외부 검토와 재설치가 필요하다. 올바른 UTF-8, 한글과 공백 경로를 허용한다. 식별자는 ASCII를 사용한다. 링크, 장치 경로, 부모 이동, 출력과 캐시의 별칭, 기존 출력 덮어쓰기는 거절한다. 경로 비교는 호스트 규칙에 따르며 특수한 파일시스템의 모든 별칭을 판별하지는 못한다.
* `windows-x64`와 `linux-x64`만 지원한다. 함수는 1~8개이며 전부 순수 i64 결과를 낸다. 입력은 1~4개, 각 축은 2개 이상의 정수로 이루어진 양 끝 포함 signed-32 범위이다. 전체 조합은 65,536개까지다. 범위가 정책과 정확히 같아야 한다. 검증은 그 범위 안에서만 유효하다.
* 각 함수에 `@spec`의 `rangeN`, `proof:exhaustive`, `nmh:data`, `result`와 `@machine_contract`의 7개 필드가 모두 필요하다. 검토된 식의 오버플로, 지원하지 않는 수식 및 검증 예산 초과는 거절한다.
* 문법은 위치를 보존한 정수 토큰, 줄 주석, 이름 있는 상수, 명시적 정수 표의 고정 인덱스, i64 매개변수, 불변 `let`, 단일 `return`, 괄호, `+`, `-`, `*`, `&`, `|`, `^`, 직접 호출로 제한한다. 외부 표가 구현과 다르거나 승인되지 않은 표가 있으면 거절한다. 검토한 표의 정적 원소만 리터럴로 내린다.
* 호출 그래프는 마지막 함수 `main`에서 도달하는 트리다. 각 하위 함수는 한 번 호출되며 기본적으로 입력을 동일한 순서와 정의역으로 전달한다. v2의 `fromCaller`는 부모 축의 명시적인 선택과 순열을 허용한다. 모든 함수의 모든 인수는 실제 값에 영향을 주어야 한다. 각 호출 결과와 참조하는 이름 있는 데이터가 결과에 미치는 영향도 별도로 증명한다. 증거가 불충분하면 수학적으로 유효한 프로그램도 거절될 수 있다.
* 절대 상한은 함수별 코드 256바이트, 명령 64개, 즉시값 적재 16개이다. 독립 수식의 후위 항 수를 T라 하면 각각 `16*(T+1)`, `8*(T+1)`, `2+floor(T/2)`로 한 번 더 제한한다. 분기와 읽기 전용 데이터 참조는 0, `branchless`는 참이어야 한다. 검증한 연산 본체의 스택, 호출, 힙 할당, 스필은 0이어야 한다. 이 한도는 호스트 전체나 진입 어댑터의 자원 상한이 아니다. 입력 검사와 ABI 어댑터는 따로 디코드한다.
* 별도의 검증기 한도도 적용된다. 소스 토큰 8,192개, 중첩 48단계, 소스 식 노드 512개, 함수·노드·입력 조합에 비례한 작업량 상한과 기존 산술 검증기의 한도를 넘으면 거절한다. 캐시와 이미지는 각각 32 MiB, 검사에 제출하는 기록은 4 MiB 이하이다.
* 일반 루프, 분기, 가변 상태, 부동소수점, 동적 LUT, 재귀, 간접 호출, FFI, 다중 파일, 베어메탈, ARM, 지원하지 않는 자원 필드는 인증하지 않는다. 일반 `gyeol-verify`의 다른 단독 증명 모드도 프로젝트 인증을 대체하지 않는다.

## 실제 검증 경로

1. 컴파일러의 명령 분기가 플래그 처리 전에 인증 명령을 분리한다. 승인된 정책과 입력의 원본 바이트를 새 임시 디렉터리에 고정한다. 검증기는 정책과 선언을 독립적으로 대조하고 모든 입력에서 소스 계산과 정책 수식을 비교한다. 누락, 사용하지 않는 입력, 살아 있지 않은 함수, 가려진 호출은 실패다.
2. 고정된 컴파일러와 검증기에서 운영자가 추출한 난수에 정책, 대상, 원본 해시를 결합한다. 원형, 변수 이름 변경, 반환식 추출과 두 홀드아웃 계열을 만든다. 홀드아웃은 교환법칙이 있는 연산의 순서 변경과 항등식 삽입, 입력별 별칭 연쇄다. 임의 텍스트 치환을 사용하지 않는다. 재검증에서는 같은 변형을 다시 구성한다. 이미 공개한 난수를 사용한 재시도는 새로운 미공개 시험이 아니다.
3. 공통 프런트엔드가 계약된 `main`과 불변 표를 원본 좌표로 처리하고 범위 검사 전용 진입 함수를 만든다. 검증기는 원형의 소스 바이트를 그대로 전달한다. 각 변형을 실제 컴파일러의 내부 개발 명령으로 검사하고 한 번의 분석으로 증명, 객체, 헤더와 심벌 맵을 수집한다. 별도로 실행 파일과 캐시 없는 참조를 생성한다. 독립 검증기는 산술 바이트와 선언 식, 모든 심벌과 호출 대상, 객체 재배치, 물리 한도, 진입 명령과 실제 호출 목적지, 실행 파일 전체 일치를 확인한다. 헤더는 새로 생성한 헤더와 바이트 해시를 대조하며 C 소비자 동작은 인증 범위 밖이다.
4. 각 변형의 결과는 독립 정책을 만족해야 한다. 변형 간 실행 파일 동일성은 요구하지 않는다. 동일 변형에 대해서는 새 참조와 전체 바이트를 비교한다. `staticCost`는 연산 본체의 코드 크기와 명령 수 합계이다. 실행 속도나 최적성을 보증하지 않는다. 명시된 자원 한도는 변형에도 적용한다.
5. 출력은 모든 판정과 최종 해시 대조가 끝난 뒤에만 발행한다. `--incremental`은 원형의 컴파일 단계에서만 쓴다. 같은 승인 정책에 묶인 캐시는 발행 직전에 기존 세대를 다시 대조한 뒤 갱신한다. 다른 정책의 자료를 덮어쓰지 않는다. `cacheSnapshotPresent`는 현재 스냅샷의 확인 여부다. 캐시 적중도 독립 검증, 참조 빌드, 홀드아웃을 생략하지 않는다. 같은 캐시 경로의 경합은 제한 시간 뒤 명시적으로 거절할 수 있다. 다른 캐시 경로는 별도 소유권으로 처리한다.

## 승인된 호출과 데이터 사용

독립 검증기는 최종 값 검사와 구조 검사를 구분한다. 예를 들어 요금을 다시 계산한 뒤 승인된 계산 함수의 결과에 0을 곱해 더하는 구현은 실제 출력이 전부 맞더라도 거절한다.

* v1 정책에서 자식 함수의 수식과 일치하는 부분식을 찾아 호출 결과 하나로 치환한다. 지원하는 덧셈 항은 계수를 모아 비교할 수 있다. 승인 상수와 표의 정적 원소는 값으로 대응시킨다. 대응 관계가 모호하거나 지원하는 방식으로 분리할 수 없으면 인증하지 않는다.
* v2에서는 승인된 이름, 표의 원소, 호출 결과를 서로 구별한다. 단순 숫자가 승인 데이터와 우연히 같아도 출처를 가정하지 않는다. 실제 역할과 값, 원본의 독립 명세를 함께 확인한다.
* 소스의 각 직접 호출 결과와 이름 있는 데이터의 출처를 추적한다. 각 입력, 호출 결과, 데이터 원소를 별개의 자유로운 64비트 값으로 두고 승인 식과 구현의 효과를 비교한다. 합쳐서 최대 32개다. 이름 있는 상수는 모두 사용해야 하며 선언한 표마다 적어도 한 원소를 사용해야 한다. 표의 모든 원소를 사용했다는 뜻은 아니다. 같은 출처는 함께 바꾸며 승인 도메인에서 비트 변화가 결과에 미치는 영향도 확인한다.
* 정규화한 식이 일치하거나 정수 다항식의 각 축 차수에 충분한 격자로 64비트 합동이 증명되어야 한다. 순수 비트식은 비트별 결정 다이어그램으로 대조한다. 혼합식은 증명된 공통 부분식만 같은 변수로 치환한다. 증명하지 못한 일반 비트식에는 다항식 판정을 쓰지 않는다. 원래의 입력 전수 검사, 오버플로 검사와 자원 한도도 유효하다.
* 독립 검증기는 인라인과 상수 접기 뒤의 기계어를 다시 디코드하여 승인 값을 대입한 수식과 비교한다. 기계어에 실제 호출 명령이나 표 읽기가 남아야 한다는 뜻은 아니다. 구조 판정과 최종 바이트 판정을 함께 요구한다. 이 증명은 외부에서 정한 정책의 적절성이나 모든 형태의 하드코딩 부재를 보증하지 않는다.

## 중단된 증분 빌드

빌드와 검증에는 검토자가 관리하는 로컬 작업 디렉터리를 사용한다. 운영체제의 파일 잠금은 작업 자식에게도 이어진다. 실행 중인 작업과 충돌하면 `stage_busy`로 거절한다. 재시도는 같은 정책과 슬롯을 가리키는 유효한 표식과 배타적 소유권을 모두 확인한 뒤에만 중단된 디렉터리를 `gyeol-recovered-…/interrupted`로 통째로 옮긴다. 재사용하거나 지우지 않는다. 성공 응답의 `recoveredStage`를 확인한다. 표식 없는 디렉터리나 식별할 수 없는 파일은 건드리지 않는다. 예약할 수 있는 슬롯이 없으면 `stage_collision`으로 거절한다. 격리된 자료에는 원본과 정책이 포함될 수 있으므로 접근을 제한하고 필요가 없어진 뒤 운영자가 확인해 정리한다. 이미 발행된 제품과 검증 기록은 이름을 바꾸거나 덮어쓰지 않는다.

## 개발과 재현

범위를 벗어난 개발에는 명시적으로 `gyeol dev check FILE --json`, `gyeol dev build FILE -o NEW`, `gyeol dev build-many -o NEW FILE ...`를 쓴다. 성공한 개발 빌드는 `certified:false`이고 프로젝트 기록을 발행하지 않는다. 개발용 `dev proof`, `dev object`, `dev header`는 기존 단독 내보내기이다. `inspect`, `query`, `extract`는 관찰 도구이며 `rebuild`와 `rebuild-seed`는 부트스트랩 명령이다. Windows의 기존 즉시 실행과 테스트는 `dev run`, `dev run-text`, `dev test`로 부른다. 과거의 암시적 미인증 빌드를 기대한 스크립트는 명시적 전환이 필요하다.

~~~sh
python3 -I -B -S tests/certification_bootstrap.py --issuers /path/to/rc2-tools --out build/generations
python3 -I -B -S tests/certification.py --tools build/trusted-bill --out build/project-evidence
python3 -I -B -S bootstrap/catalog.py --check
~~~

시험은 예제 앱의 독립 계산, 입력 범위, 승인 정책 변경과 잘못된 계산, 도구 교체와 증거 변조, 냉·온 캐시, 명시적 개발 경로를 검사한다. 홀드아웃은 검사한 후보에 대한 경험적 증거다. 일반 프로그램의 정확성이나 모든 하드코딩의 부재는 보장하지 않는다.
