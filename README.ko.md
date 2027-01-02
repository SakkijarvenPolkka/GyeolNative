# GNlang (Gyeol Native) · 결 프로그래밍 언어

[English](README.md) · 한국어 이름은 **결**입니다. 명령어 `gyeol`, 확장자 `.gy`와 기존 `Gyeol-` 배포 파일명은 유지합니다.

**0.2.0** · [변경 내역](native/docs/changes.md) · [배포 파일](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0) · [MIT](LICENSE)

**결**은 Windows와 Linux의 x86-64 환경에서 실행되는 저수준 프로그래밍 언어이자 네이티브 컴파일러입니다. 두 환경에서 모두 x86-64 실행 파일과 오브젝트, x86-64·AArch64·RV64IM용 보드 이미지, x64 UEFI 응용 프로그램을 만들 수 있습니다. 시드와 컴파일러를 결 자체와 결 어셈블리로 구현했습니다. 목표는 이 기반 위에 고수준 언어를 처음부터 쌓는 것입니다. AI가 작성한 저수준 코드를 사람이 검토할 수 있도록, 지원하는 함수에서는 `@spec`으로 계산 결과를 지정하고 `@machine_contract`로 기계어 자원을 제한합니다. 새 문법을 늘리기 전에 일반 코드에서 같은 계산을 다르게 써도 결과와 오류 위치가 유지되는지 확인합니다.

*GNlang (Gyeol Native) is a low-level language with a self-hosted compiler for Windows and Linux x86-64. It also emits flat images for x86-64, AArch64 and RV64IM. [Read this in English](native/README.md).*

## 0.2.0 시작하기

기본 `check`, `build`, `proof`, `object`, `header`, `verify`는 검토한 정책이 있는 프로젝트용입니다.
모든 함수의 `@spec`, `@machine_contract`, `nmh:data`를 확인하고 독립 실행 파일 `gyeol-verify`가 완성된 기계어와 증거를 대조합니다.
필수 파일이나 선언이 빠지면 거절합니다. 인증에 필요한 프로젝트 도구는 [설치와 이전 안내](native/docs/rc4.md)에서 확인하세요.

첫 인증 프로필은 Windows와 Linux x64의 단일 파일 순수 i64 호출 트리에 한정됩니다.
반복문, FFI, 재귀, 부동소수점, 동적 표 조회와 여러 파일은 명시적인 미인증 개발 모드에서 사용하세요.
기존 코드를 시험하려면 `native` 폴더에서 Windows는 `.\build\gyeol.exe dev build examples\sum.gy -o build\sum.exe`, Linux는 `./build/gyeol-linux-x64 dev build examples/sum.gy -o build/sum`을 실행하세요.
실행 인수 `99`의 결과는 `4950`입니다. 개발 성공에는 인증 영수증이 없습니다.

[인증 범위와 신뢰 경계](native/docs/closed-project.md) · [검증 및 출시 기준](native/docs/release-readiness.md)
아래의 이전 기능별 예제는 개발 모드를 사용합니다. 단독 산술 검증의 지원 범위와 프로젝트 인증의 지원 범위는 다릅니다.

## 0.2.0 RC2 통합판

RC1의 기계어 자원 검사와 실행 이미지 대조를 유지하면서 [스칼라 증명](native/docs/spec-extended.md)의 입력 수와 조각별 다항식 검사를 확장했습니다.
[증분 빌드](native/docs/incremental.md)는 읽기와 쓰기 모두 파일 전체를 복사하지 않고 처리합니다. [변경 내역](native/docs/changes.md)에서 재현 절차와 적용 범위를 확인할 수 있습니다.

## 0.2.0 RC1에서 달라진 점

**No More Hardcoding(노모어하드코딩)**은 같은 계산을 다르게 썼을 때 생기는 오류를 찾고, 선언한 조건을 최종 기계어가 지키는지 검사합니다.

- [정수 함수](native/docs/scalar-symbolic.md)에 `proof: auto`를 지정하면 입력 범위와 식에 따라 전수 검사, 다항식, 비트벡터 증명을 차례로 검토합니다. [구간별 다항식](native/docs/scalar-pieces.md)은 `proof: pieces`로 직접 선택합니다. 증명 예산을 넘기면 거절합니다.
- [기계어 계약](native/docs/leaf-resources.md)에 즉시값을 넣는 명령 수, 참조하는 읽기 전용 데이터의 크기, 분기 허용 여부를 지정할 수 있습니다. 이 조건만으로 모든 특수 처리를 찾아낼 수는 없습니다.
- [독립 검증기](native/docs/scalar-image.md)가 지원하는 정수 함수의 오브젝트와 실행 이미지에서 코드와 심벌을 대조합니다. 이미지 대조에는 신뢰할 수 있는 환경에서 다시 빌드한 참조본이 필요합니다.
- [벡터·행렬 회귀 검사](native/docs/generalization-review.md)에서 지역 변수 위치와 같은 주소의 반복 읽기를 바꿔 결과와 최적화 적용 여부를 따로 확인합니다. 파일 범위 `i64` 상수에는 `const WIDTH = 2 * (3 + 1);` 같은 정적 식도 쓸 수 있습니다.

## Preview 44.1에서 달라진 점

- `vec[f32]` 원소를 바꾸는 반복문도 최적화합니다. 서로 독립인 연속 원소는 네 개씩 계산하고, 나머지 원소는 하나씩 계산합니다. [측정과 재현 방법](native/docs/changes.md#reproduce-the-vector-comparison)
- `to_f32(2.5)`처럼 리터럴을 변환하는 연산을 지원되는 반복문 밖으로 옮겼습니다. 소수 리터럴은 여전히 `f64`로 읽습니다.
- `explain S202`와 `array_sum` 안내에 `f32`를 추가했습니다. 출력 파일이 이미 있어 `S503`만 받았다면 새 이름을 쓰세요. 교체할 때만 `--overwrite`를 사용합니다.

## 스칼라 함수 검증하기

RC2는 [스칼라 `@spec` 확장](native/docs/spec-extended.md)을 지원합니다. Windows와 Linux에서는 하나 이상인 각 인자와 반환값의 형식을 각각 `i64`, `f32`, `f64` 중에서 고를 수 있습니다. [세 형식을 함께 쓰는 예제](native/examples/scalar_mixed.gy)에서는 인자를 선언한 순서대로 `range0`부터 `range5`까지 지정합니다. 입력이 더 많으면 [v8 검증기](native/docs/scalar-proof-v8.md)가 각 스택 인자의 위치와 폭도 확인합니다. [Portable 실행 파일](native/docs/scalar-portable.md)은 원본 소스로 다시 빌드해 대조합니다. 기본 설정에서는 65,536개 조합까지 전수 검사하고, 그보다 큰 범위에서는 다항식이나 비트벡터로 전체 범위를 증명할 수 있는지 먼저 확인합니다. 모든 조합을 직접 검사하려면 `proof: exhaustive`를 지정하세요. 작업 예산 한 단위는 기본 연산 65,536회입니다. 한 조합을 검사하는 데 필요한 연산 수는 기준식과 기계어에 따라 달라집니다.

비트벡터 증명에서는 기준식과 기계어가 같은 연산을 하는지 64비트 값 단위로 대조합니다. 정수 연산의 안전성을 한 번에 확인하기 어려우면 입력 구간을 나눠 검사합니다. 비트별 결정 다이어그램을 완성하지 못해도 예산 안에서 모든 조합을 검사할 수 있으면 전수 검사로 마칩니다.

[반복문과 재귀 예제](native/examples/scalar_flow.gy)는 같은 합을 세 가지 방식으로 계산합니다. [정수](native/examples/scalar_mutual.gy)와 [부동소수점](native/examples/scalar_real_cycle.gy) 상호 재귀 예제에서는 두 함수가 서로를 호출할 때마다 상대 함수의 입력 범위를 지키는지도 검사합니다. 호출 결과를 그대로 반환하는 연쇄 호출은 컴파일러가 작업 목록으로 처리합니다.

[부동소수점 인자를 직접 받는 함수](native/examples/scalar_direct.gy)와 [비트열을 `i64`로 받는 함수](native/examples/scalar_float.gy) 모두 IEEE 비트열로 입력 범위를 적고 결과 비트까지 검증합니다. [`fma`](native/examples/scalar_fused.gy)는 곱셈과 덧셈을 마친 뒤 한 번만 반올림합니다. 이 기계어를 실행하려면 CPU가 FMA3을 지원하고 운영체제에서 AVX를 사용할 수 있어야 합니다.

기계어로 내보낼 때는 [`sin`·`cos`·`exp`는 −2부터 2까지, 자연로그 `log`는 0.5부터 2까지](native/examples/scalar_math.gy) 지원합니다. 검증기는 단계마다 반올림하는 근사식과 결과가 정확히 일치하는지 확인합니다. 실제 함수값과의 [절대 오차 상한](native/docs/scalar-proof-v6.md)은 별도로 계산합니다. 전체 입력 범위에 걸쳐 소프트웨어로 수학 연산을 검증하려면 [`proof: portable`](native/docs/scalar-portable.md)을 사용하세요. 이 모드의 증명 대상은 연산 계획이며, 기계어와 실행 시 자원 사용량은 검증 범위에서 제외됩니다.

## Preview 44에서 달라진 점

- Windows와 Linux에서 [`f32`로 계산](native/docs/changes.md#store-and-compute-with-f32)할 수 있습니다. 고정 배열과 벡터는 원소 하나를 4바이트에 저장합니다.
- [행렬곱 반복문](native/docs/backend.md#binary32-and-binary64-loops-on-x86-64)에서 결과 열이 서로 독립이고 범위와 메모리 겹침을 확인할 수 있으면 `i64`·`f64` 벡터를 최대 8열씩 처리합니다. 각 결과의 덧셈 순서를 유지합니다.
- [`distinct` 정수형](native/docs/distinct.md)을 구조체와 바이트 레이아웃 필드, 베어메탈 함수, 지원하는 SIMD 커널 서명에 쓸 수 있습니다. 저장 폭이 같아도 선언한 이름이 다르면 잘못된 대입을 막습니다.
- `--force`로도 출력을 거절하면 [`S503` 원인표](native/docs/parallel.md#why-an-output-was-refused)와 대조할 수 있도록 `outputReason`과 설명을 출력합니다. 운영체제 오류가 있으면 실패한 단계와 오류 코드도 표시합니다.

## Preview 43에서 달라진 점

[`S325`가 났던 세 예제](https://github.com/SakkijarvenPolkka/GyeolNative/issues/18)의 포화 덧셈, 격자 거리, 볼링 점수는 원래 식 그대로 컴파일됩니다. 레지스터가 부족할 때 일부 짧은 계산을 마지막 사용 지점에서 다시 수행할 수 있게 했습니다. 검증 입력 수와 기계어 자원 상한은 그대로입니다.

[미로 예제](https://github.com/SakkijarvenPolkka/GyeolNative/issues/19)처럼 여러 벡터를 정해진 값으로 채우는 반복문은 각 벡터에 남은 공간만큼 묶어서 처리합니다. [측정 결과와 적용 조건](native/docs/changes.md#preview-43--scalar-contracts-vector-loops-and-cli-outputs)을 확인하세요.

컴파일러 옵션은 명령 뒤에서 입력 파일 앞뒤로 옮길 수 있습니다. 기본값은 기존 파일을 보존합니다. 아래 두 번째 명령처럼 [`--overwrite`를 명시](native/docs/parallel.md#replacing-an-output)하면 새 파일을 완성한 뒤 교체합니다. Windows용 ZIP의 `native` 폴더에서 처음에는 새 이름을 사용하세요.

```powershell
.\build\gyeol.exe dev build examples\affine.gy -o build\affine43.exe
.\build\gyeol.exe dev build --overwrite -o build\affine43.exe examples\affine.gy
.\build\affine43.exe
```

## Preview 42.5에서 큰 프로그램 병렬 빌드하기

함수가 65,536개를 넘는 모듈에서 병렬 빌드만 `S501`로 중단되던 문제를 고쳤습니다. 작업자는 각 함수의 길이를 재고, 조정 프로세스가 최종 위치를 정해 함수 목록을 만듭니다. Linux에서는 조정 프로세스가 작업자 생성을 마친 뒤에 코드 생성을 시작합니다.

`build --jobs 4`와 `build-many --jobs 4`는 작업자 수의 상한을 정합니다. CPU나 메모리가 부족하면 더 적은 수로 빌드할 수 있습니다. [7만 함수 대조 시험](native/docs/parallel.md#check-parallel-placement-across-65536-functions)은 파일 전체와 실행 결과를 비교하고 단계마다 실제로 작업자가 몇 명 실행됐는지 확인합니다.

## Preview 42에서 바이너리 패킷 처리하기

[패킷 예제](native/examples/packet.gy)는 헤더에 적힌 길이와 실제 바이트 수를 대조한 뒤 두 채널의 합을 헤더에 기록합니다. 표본 두 쌍 `(1, 2)`, `(3, 4)`를 보내면 합은 각각 `4`, `6`이 됩니다. 본문은 그대로 유지됩니다. 입력 길이가 맞지 않으면 표준 오류에 원인을 쓰고 종료 코드 2를 돌려줍니다.

[두 운영체제에서 실행하는 방법](native/docs/changes.md#preview-42--read-and-update-a-binary-packet)에는 입력과 예상 출력이 바이트 단위로 나와 있습니다. 예제는 `static_assert`로 헤더 배치를 확인하고, 부분 슬라이스로 헤더와 본문을 나눕니다. [바이트 순서 변환 모듈](native/stdlib/endian.gy)은 정렬되지 않은 위치의 빅엔디언 값도 읽습니다.

## 네 입력 검증하기

[격자 지연 시간](native/examples/pop_delay.gy)은 두 점의 좌표 네 개를 받아 한 칸마다 40밀리초를 더합니다. 좌표가 각각 0부터 6까지여서 `@spec`은 2,401가지 조합을 전부 확인합니다. 두 점이 양끝에 있으면 실행 결과는 `480`입니다. `native`에서 [현재 소스를 빌드](native/docs/spec-extended.md)한 뒤 새 출력 이름으로 실행하세요.

~~~powershell
.\build\gyeol.exe dev check examples\pop_delay.gy --json
.\build\gyeol.exe dev build examples\pop_delay.gy -o build\delay.exe
.\build\delay.exe 0 0 6 6
.\build\gyeol.exe dev build verify_scalar.gy -o build\gyeol-verify.exe
.\build\gyeol-verify.exe capabilities --json
.\build\gyeol.exe dev proof examples\pop_delay.gy -o build\delay.json --target windows-x64
.\build\gyeol.exe dev object examples\pop_delay.gy -o build\delay.obj --target windows-x64
.\build\gyeol-verify.exe build/delay.json --object build/delay.obj
~~~

| 검사 | 지원 범위 |
|---|---|
| `gyeol dev check`와 `proof` | 네이티브와 [Portable](native/docs/scalar-portable.md) 모두 선언한 매개변수 수를 따릅니다. [네이티브 검증 예제](native/examples/scalar_stack.gy)는 레지스터와 스택을 함께 씁니다. 작은 범위에서도 [자동 증명](native/examples/spec_auto.gy)을 쓰려면 `proof: auto`를 지정하세요. 범위 선언 다음에 `work: N`을 쓰면 해당 함수에 별도 작업 예산을 배정합니다. |
| `gyeol-verify` | Windows·Linux 단독 산술 증명을 다시 계산합니다. 한 함수의 인자와 반환값에 두 가지 이상의 형식을 섞으면 모듈 전체에 [v7](native/docs/scalar-proof-v7.md) 매니페스트를 씁니다. 그 밖에는 [선택 규칙](native/docs/scalar-proof-targets.md)에 따라 v1~v6을 유지합니다. 검사기 예산은 `--work N`으로 따로 지정합니다. |
| `gyeol-recheck` | [관측값 파일](native/docs/scalar-io.md)의 행을 대조합니다. 선언에 맞춰 입력 개수를 정하고 `--work`와 `--max-bytes`로 검사 예산을 지정할 수 있습니다. |
| `--target bare-x64` | [픽셀 바이트 위치](native/examples/pixel_offset.gy)의 65,536개 조합을 검사합니다. 단독 보고서는 두 독립 검사기의 입력으로 쓸 수 없습니다. |

세 명령 모두 `capabilities --json`으로 범위를 확인할 수 있습니다. [오류 위치 안내](native/docs/kernel-abi.md#ordinary-integer-expressions)는 인자가 너무 많거나 타입이 맞지 않을 때와 범위 선언이 잘못됐을 때를 구분합니다.

### 한 명령에서 검사 선택하기

[선택형 개발 도구](native/docs/scalar-io.md#one-command-for-three-checks)를 함께 설치하면 `bootstrap/scalar.py`에서 검사 방식을 고를 수 있습니다. 위에서 만든 `delay.json`, `delay.obj`와 `gyeol-verify.exe`를 그대로 씁니다. 결과는 한 줄의 JSON입니다.

~~~powershell
.\build\gyeol.exe dev build recheck_scalar.gy -o build\gyeol-recheck.exe
.\build\gyeol.exe dev build examples\scalar_io.gy -o build\gap.exe
.\build\gap.exe | Out-File -NoClobber -Encoding ascii build\observed.jsonl

py -3 -I -B -S bootstrap/scalar.py --help
py -3 -I -B -S bootstrap/scalar.py source --dev examples/pixel_offset.gy --target bare-x64
py -3 -I -B -S bootstrap/scalar.py verify build/delay.json --object build/delay.obj
py -3 -I -B -S bootstrap/scalar.py recheck examples/scalar_io.json build/observed.jsonl
~~~

`source`는 컴파일러가 기준식을 검사합니다. `verify`는 독립 검사기가 증명 자료와 지정한 오브젝트를 대조합니다. `recheck`는 입력과 관측값이 맞는지 확인합니다. 파일이 없거나 형식이 다르면 실패합니다. JSON의 `scope`는 검사 범위, 실패 시 `reason`은 원인입니다. 종료 코드 0은 성공, 1은 데이터 오류나 불일치, 2는 사용법·입출력·지원 범위·예산 문제를 뜻합니다. Python은 이 선택 도구에만 필요합니다. 위의 결 실행 파일 세 개는 각각 독립적으로 쓸 수 있습니다.

## 두 입력으로 시작하기

[정수 산술 예제](native/examples/bare_scalar.gy)는 `x * 3 + y`를 계산합니다. `native`에서 다음 명령을 실행하면 `bare-x64`용으로 두 인자의 가능한 조합 80개를 확인합니다. 본문의 `x * 3`을 `x * 4`로 바꾸면 컴파일러가 첫 반례 `[-8, -2]`와 기대값 `-26`, 실제값 `-34`를 알려 줍니다.

~~~powershell
.\build\gyeol.exe dev check examples\bare_scalar.gy --json --target bare-x64
.\build\gyeol.exe dev proof examples\bare_scalar.gy -o build\scale.json --target bare-x64
~~~

[단독 산술 보고서](native/docs/bare-scalar.md)는 기계어의 산술 결과를 기준식과 대조합니다. 보드 이미지나 실물 장치의 동작은 검증 범위 밖입니다. 프로그램을 실행해 얻은 정수 입출력은 [별도 검사기](native/docs/scalar-io.md)로 대조할 수 있습니다. [Linux 명령과 165개 입력 예제](native/docs/changes.md)를 참고하세요.

### Windows와 Linux 오브젝트의 산술 결과 확인하기

[인덱스 예제](native/examples/owner_returns_g74.gy)는 행 목록과 이름별 위치를 한 구조체로 반환합니다. 새 항목을 추가한 다음, 따로 만든 인덱스가 그대로인지 확인합니다. [분기 예제](native/examples/scalar_branches.gy)는 두 수를 비교해 일찍 반환하는 함수의 결과를 독립적인 수식과 대조합니다. 두 예제의 실행 결과는 각각 `42`입니다.

`native`에서 다음 명령으로 산술 증명을 다시 확인할 수 있습니다. 출력에는 새 이름을 쓰세요.

~~~powershell
.\build\gyeol.exe dev build verify_scalar.gy -o build\gyeol-verify.exe
.\build\gyeol.exe dev proof examples\scalar_branches.gy -o build\branch.json --target windows-x64
.\build\gyeol.exe dev object examples\scalar_branches.gy -o build\branch.obj --target windows-x64
.\build\gyeol-verify.exe build/branch.json --object build/branch.obj
~~~

검사기는 결로 작성했으며, 오브젝트의 해당 바이트와 공개 심벌을 확인하고 산술 결과를 다시 계산합니다. 파일 작성자의 신원이나 프로그램 전체의 동작을 보증하지 않습니다. [Linux에서 실행하기](native/docs/changes.md) · [1~3입력용 명세](native/docs/scalar-proof-v1.md) · [소유권과 빌림](native/docs/memory.md)

## 증분·병렬 빌드

[Preview 44.1 배포본으로 새 컴파일러를 빌드](native/docs/selfhost.md#preview-441-to-rc1)한 뒤 `native`에서 실행하세요. 아래 명령은 같은 입력을 작업자 수만 바꿔 두 번 빌드합니다. 처음에는 전용 캐시 파일을 만들고, 두 번째에는 완성된 실행 파일을 재사용합니다. 두 출력 파일은 내용이 같으며 실행 결과는 `41`입니다.

~~~powershell
.\build\gyeol.exe dev build --jobs 2 examples\affine.gy -o build\a.exe --incremental build\affine.gic
.\build\gyeol.exe dev build --jobs 1 examples\affine.gy -o build\b.exe --incremental build\affine.gic
.\build\b.exe
~~~

~~~sh
./build/gyeol-linux-x64 dev build --jobs 2 examples/affine.gy -o build/a --incremental build/affine.gic
./build/gyeol-linux-x64 dev build --jobs 1 examples/affine.gy -o build/b --incremental build/affine.gic
cmp build/a build/b
./build/b
~~~

출력에는 새 파일 이름을 쓰세요. [증분 캐시](native/docs/incremental.md)에는 원본 코드와 실행 파일이 들어가므로 본인만 관리하는 디렉터리에 두세요. [병렬 빌드](native/docs/parallel.md)의 `--jobs` 값은 작업자 수의 상한입니다. 단일 함수나 장치용 코드는 직렬로 생성합니다. [`bare-x64` 예제](native/docs/changes.md#flat-x64-images)는 같은 알고리즘을 운영체제 없이 호출할 수 있는 코드로 만듭니다.

## 0.2.0 다운로드

처음 사용한다면 실행 파일, 소스, 발급기, 자체 시험이 들어 있는 [Windows x64 오프라인 ZIP](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0/Gyeol-0.2.0-win64-offline.zip) 또는 [Linux x64 오프라인 ZIP](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0/Gyeol-0.2.0-linux-x64-offline.zip)을 선택하세요. 체크섬을 대조하고 빈 폴더에 푼 뒤 첫 화면의 README를 따라가세요. 아래의 작은 플랫폼 ZIP은 전체 시험을 실행하려면 같은 버전의 개발 도구 ZIP을 합쳐야 합니다. [설치와 정책 이전](native/docs/rc4.md)에는 기존 코드와 새 정책을 구분하는 방법이 나옵니다.

[Windows x64](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0/Gyeol-0.2.0-win64.zip) · [Linux x64](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0/Gyeol-0.2.0-linux-x64.zip) · [소스](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0/Gyeol-0.2.0-src.zip) · [BMP 필터](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0/Gyeol-0.2.0-bmp.zip)

[독립 검증기 2종](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0/Gyeol-0.2.0-verifiers.zip) · [커널과 헤더](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0/Gyeol-0.2.0-kernels.zip) · [선택형 개발 도구](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0/Gyeol-0.2.0-tools.zip) · [재검증 자료](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0/Gyeol-0.2.0-verification.zip) · [검증 기록](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0/verification.json) · [SHA256SUMS](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0/SHA256SUMS)

## 대상 선택하기

플랫폼별 배포 ZIP을 풀고 `native`에서 Windows는 `.\build\gyeol.exe --help`, Linux는 `./build/gyeol-linux-x64 --help`를 실행하세요. 소스만 받았다면 먼저 [컴파일러를 빌드하세요](#결로-다시-빌드하기).

| `--target` | `build`·`build-many`로 만드는 파일 | `object`로 내보내는 형식과 호출 규약 |
| --- | --- | --- |
| `windows-x64` | PE32+ 실행 파일 | COFF · Microsoft x64 |
| `linux-x64` | ELF64 실행 파일 | ELF64 · System V AMD64 |
| `bare-x64` | x86-64 기계어 이미지 | 지원하지 않음 |
| `bare-arm64` | AArch64 기계어 이미지 | 지원하지 않음 |
| `bare-rv64` | RISC-V RV64IM 기계어 이미지 | 지원하지 않음 |
| `uefi-x64` | PE32+ EFI 응용 프로그램 | 지원하지 않음 |

`build`의 기본 대상은 컴파일러를 실행하는 운영체제입니다. **내보내기의 기본 대상은 Windows에서도 `linux-x64`입니다.** 파일 이름을 `.obj`로 끝내도 대상은 바뀌지 않습니다. `check`·`check-many`에서는 빌드할 대상을, `check --export`·`object`·`header`·`proof`에서는 호출할 프로그램에 맞는 동일한 대상을 지정하세요. Preview 35에서는 헤더와 오브젝트의 호출 규약이 달라도 링크가 되어 인자가 잘못 전달될 수 있습니다. 새 버전으로 옮길 때는 [헤더·오브젝트·검증 보고서를 함께 다시 만들고](native/docs/kernel-abi.md#match-a-header-to-an-object) 호출자도 새 헤더로 다시 컴파일하세요. C 호출 문법과 기계 호출 규약은 그대로입니다. 공개 링크 심벌은 보고서의 `exports[].linkSymbol`에서 확인하세요.

Preview 37에서는 헤더를 포함해도 같은 이름의 구조체 멤버나 메서드가 바뀌지 않습니다. Preview 36과 `linkSymbol`이 같으면 기존 오브젝트를 계속 쓸 수 있습니다. 기존 매크로를 없애려면 새 헤더로 호출자를 다시 컴파일하세요. 여러 파일에서 같은 함수를 콜백으로 쓸 때는 등록한 포인터를 보관했다가 그 값으로 해제하세요. [호출 규약과 주소의 범위](native/docs/kernel-abi.md#match-a-header-to-an-object)를 참고하세요.

## Windows 프로그램에서 결 함수 호출하기

[세 정수로 곱셈과 덧셈을 하는 함수](native/examples/affine.gy)를 Windows x64 오브젝트로 내보낼 수 있습니다. `native`에서 다음 명령을 실행하세요.

~~~powershell
.\build\gyeol.exe dev check --export examples\affine.gy --json --target windows-x64
.\build\gyeol.exe dev object examples\affine.gy -o build\affine.obj --target windows-x64
.\build\gyeol.exe dev header examples\affine.gy -o build\affine.h --target windows-x64
.\build\gyeol.exe dev proof examples\affine.gy -o build\affine-win64.json --target windows-x64
~~~

[호출 예제](native/docs/kernel-abi.md#call-a-gyeol-function-from-windows)에서 `affine(12, 3, 5)`의 결과는 `41`입니다. 커널 묶음의 `win64/`에 Windows용 오브젝트와 헤더, 검증 기록이 함께 들어 있습니다. 위 보고서의 `format`은 `COFF`, `abi`는 `ms-x64`입니다. [Linux용 내보내기](native/docs/kernel-abi.md#export-a-system-v-object)에서는 각각 `ELF64`와 `sysv-amd64`입니다.

`@spec`과 `@machine_contract`가 검사하는 범위는 두 형식이 공유하는 함수 본문입니다. Windows 호출 규약에 맞춰 인자를 옮기고 레지스터를 복원하는 진입 코드는 [별도 검사](native/docs/kernel-abi.md#microsoft-x64-entry-and-unwind-records)를 거칩니다.

## 외부 라이브러리와 연결하기

Windows와 Linux x64에서 `@extern`으로 외부 함수를 선언하고 `@unsafe` 함수에서 호출할 수 있습니다. 아래 예제는 Linux에서 현재 프로세스의 ID를 출력합니다.

~~~gy
@extern("libc.so.6","getpid") fn process_id()->i32;

@unsafe fn main()->i64 {
    return process_id();
}
~~~

Windows에서는 첫 줄을 `@extern("KERNEL32.dll","GetCurrentProcessId") fn process_id()->u32;`로 바꾸세요. 라이브러리는 프로그램 시작 시 운영체제가 불러옵니다. 실제 함수의 인자와 반환형이 선언과 일치하는지 확인하세요. 잘못된 선언이나 수명이 끝난 주소를 넘기면 프로세스가 종료되거나 메모리가 손상될 수 있습니다.

[스레드 예제](native/examples/ffi/thread.gy)는 `@callback` 함수에서 세 수를 더하고, 호출한 쪽에서 작업이 끝날 때까지 기다립니다. [UDP 예제](native/examples/ffi/udp.gy)는 운영체제가 고른 로컬 포트로 바이트 세 개를 보내고 확인합니다. 두 예제 모두 `42`를 출력합니다. [운영체제별 실행 명령과 호출 규약](native/docs/foreign.md#run-the-examples)을 참고하세요.

## 운영체제 없이 실행하기

[센서 예제](native/examples/device/samples.gy)는 16비트 측정값을 앞선 값과의 차이로 바꿉니다. 같은 함수를 Windows·Linux 프로그램에서 호출하거나 AArch64·RV64IM 가상 보드에 올릴 수 있습니다. `native`에서 다음 명령으로 실행 파일과 보드 이미지를 만듭니다.

~~~sh
./build/gyeol-linux-x64 dev build-many -o build/samples examples/device/samples.gy examples/device/host.gy
./build/samples
./build/gyeol-linux-x64 dev check-many examples/device/samples.gy examples/device/virt-arm64.gy --json --target bare-arm64
./build/gyeol-linux-x64 dev build-many -o build/arm.bin examples/device/samples.gy examples/device/virt-arm64.gy --target bare-arm64
./build/gyeol-linux-x64 dev check-many examples/device/samples.gy examples/device/virt-rv64.gy --json --target bare-rv64
./build/gyeol-linux-x64 dev build-many -o build/rv.bin examples/device/samples.gy examples/device/virt-rv64.gy --target bare-rv64
~~~

Windows에서는 `build/gyeol.exe`로 같은 보드 이미지를 생성할 수 있습니다. 일반 프로그램은 `42`를 출력합니다. 두 가상 보드는 값이 42인 바이트 하나(`*`)와 줄바꿈을 전송합니다. [기기별 빌드와 QEMU 실행](native/docs/systems.md)에 메모리 배치와 진입 조건을 설명했습니다.

`bare-x64`, `bare-arm64`, `bare-rv64`는 정수와 포인터 연산을 지원하며, 호출자가 스택을 준비하거나 `@boot`로 스택의 시작 주소를 정합니다. `uefi-x64`는 [UEFI 응용 프로그램](native/examples/device/efi.gy)을 만듭니다. 보드와 UEFI에는 `.gy` 소스를 사용하세요. 이 대상들은 문자열·컬렉션·파일 서비스, 부동소수점, GIR, `--timed`와 검증된 커널 내보내기를 지원하지 않습니다.

[QEMU 전용 페이지 할당 예제](native/docs/systems.md#taking-pages-after-exitbootservices-in-qemu)는 펌웨어가 알려 준 크기로 메모리 지도를 읽고 `ExitBootServices` 성공 후 4KiB 페이지를 할당합니다. 이 예제는 펌웨어로 돌아가지 않으므로 가상 머신에서만 실행하세요.

`@unsafe` 함수는 지정한 주소를 직접 읽고 쓰거나 인라인 어셈블리를 실행할 수 있습니다. 이 영역에서는 주소, 정렬, 수명과 레지스터 규약을 작성자가 책임집니다. `@spec`과 `@machine_contract`가 원시 포인터나 임의의 명령을 검증해 주지는 않습니다.

## 결 본체의 표기

30부터 함수의 매개변수마다 타입을 쓰고 반환 타입을 명시합니다. 값을 돌려주지 않는 함수는 `->unit`을 씁니다. 단순 문장은 세미콜론으로 끝내고 대입에는 `=`을 씁니다. 여러 조건은 `else if`로 이어 쓸 수 있습니다.

외부 메모리의 필드 위치는 [`@layout` 선언](native/docs/systems.md#checking-an-external-memory-layout)으로 계산합니다. 예를 들어 `struct Packet @layout(16,8) { tag:u8, length:u32, next:i64 }`에서 `offsetof(Packet,length)`는 4입니다. 선언한 크기나 정렬이 실제 계산과 다르면 빌드를 중단합니다.

~~~gy
fn main()->i64 {
    vec values:i64;
    vec_push(values,21);
    values[0]=values[0]*2;
    return values[0];
}
~~~

이 프로그램은 `42`를 출력합니다. 이전 결 소스는 [변환 안내](native/docs/frontend.md#migrating-a-core-source)를 참고하세요. 선택형 개발 도구의 [변환기](native/bootstrap/migrate.py)는 Preview 28·29 원본을 읽어 두 컴파일러로 검사하고 새 폴더에 저장합니다. 표준 라이브러리 등 함께 빌드하던 파일도 같은 순서로 넘겨 주세요.

## 상위 언어에서 함수의 결과 검증하기

[결로 작성한 번역기](native/examples/frontend.gy)로 [인접 바이트의 가장 큰 차이를 구하는 프로그램](native/examples/contrast.txt)을 빌드해 보세요. 함수 선언에 입력 범위와 결과식을 함께 적을 수 있습니다.

~~~text
fn distance(a: 0..255, b: 0..255) @spec max(a,b) - min(a,b) {
    let d = a - b;
    return max(d,-d);
}
~~~

기준식은 두 값이 이루는 구간의 폭을 구하고, 본문은 차의 절댓값을 구합니다. 결은 최종 기계어를 독립적으로 디코딩해 65,536가지 입력 쌍에서 두 결과를 비교합니다. `@machine_contract`는 코드 크기나 명령어 수 등을 추가로 제한할 때 씁니다.

배포본의 `native` 디렉터리에서 실행하세요. 같은 이름의 출력이 있으면 새 이름을 사용하세요.

~~~sh
./build/gyeol-linux-x64 dev build examples/frontend.gy -o build/translate
./build/translate examples/contrast.txt build/contrast.gir
./build/gyeol-linux-x64 dev proof build/contrast.gir -o build/contrast.json
./build/gyeol-linux-x64 dev build build/contrast.gir -o build/contrast
./build/contrast 10752
~~~

~~~powershell
.\build\gyeol.exe dev build examples\frontend.gy -o build\translate.exe
.\build\translate.exe examples/contrast.txt build/contrast.gir
.\build\gyeol.exe dev proof build\contrast.gir -o build\contrast.json
.\build\gyeol.exe dev build build\contrast.gir -o build\contrast.exe
.\build\contrast.exe 10752
~~~

`10752`는 16진수로 `0x2A00`입니다. 두 바이트의 차이는 `42`입니다. 예제 사본에서 `a - b`를 `a + b`로 바꾸고 다른 이름으로 다시 번역한 뒤 `proof` 또는 `build`를 실행하면 `S324`가 발생합니다. 첫 반례는 입력 `[1, 1]`, 기대값 `0`, 실제값 `2`입니다. 검증 범위는 `distance`이며 호출부의 반복문은 [실행 검사](native/tests/frontend.py)에서 확인합니다.

상위 언어는 `if`, `else if`, `while`, `for i in 0..n`과 비트 연산을 지원합니다. [연결된 GIR](native/docs/target-v1.md#embedded-declarations)을 GIB로 묶으면 함수 이름과 계약 선언이 보존됩니다. `&&`와 `||`는 필요한 피연산자만 평가합니다. 바이트 버퍼에 `300`을 쓰는 경로를 실행하면 원본 위치를 가리키는 `R007`로 멈춥니다.

[같은 과제 여섯 개](native/bench/frontends.py)의 완성된 소스는 `o200k_base` 기준 결 462토큰, 상위 언어 426토큰이었습니다. 29보다 본체는 19토큰 늘었고 상위 언어는 같습니다. [측정 방법과 결과](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.31-dev/native/docs/changes.md#what-the-token-counts-measure)에 과제별 수치를 공개했습니다. [별도 모델 실험](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.31-dev/native/docs/changes.md#model-trial)에서 첫 시도와 재시도를 비교했습니다. GPT의 추론 토큰 절감 여부는 아직 알 수 없습니다.

## 파일과 파이프 사용하기

결 컴파일러와 소형 시드, 기록 도구, 외부 함수를 선언하지 않은 실행 파일은 외부 언어 런타임을 요구하지 않습니다. Linux에서는 시스템 호출을 사용하고 Windows에서는 운영체제의 파일·메모리·프로세스 API를 사용합니다. Python 검증·배포 도구와 C·C++ 대조 코드는 선택형 개발 도구에 따로 담았습니다. 해당 묶음의 `native/`를 같은 버전의 소스 또는 플랫폼 묶음에 복사하면 됩니다.

[결로 작성한 BMP 필터](native/examples/bmp.gy)는 24비트와 32비트 비압축 BMP의 색상만 회색조로 바꿉니다. `native`에서 실행하세요. 아래 예시는 `src/input.bmp`와 `build` 디렉터리가 있는 상태를 가정합니다. 같은 이름의 출력 파일이 있으면 원본을 보존합니다.

~~~powershell
.\build\gyeol.exe dev build examples\bmp.gy -o build\bmp.exe
.\build\bmp.exe src/input.bmp build/gray.bmp
~~~

~~~sh
./build/gyeol-linux-x64 dev build examples/bmp.gy -o build/bmp
./build/bmp src/input.bmp build/gray.bmp
./build/bmp < src/input.bmp > build/stream.bmp
~~~

인자 없이 실행하면 `stdin_bytes()`로 끝까지 읽고 `write_bytes(file)`로 변환한 바이트만 내보냅니다. 셸의 `>`는 기존 파일을 덮어쓸 수 있으므로 새 파일 이름을 사용하세요. 파일 API는 각 디렉터리를 핸들로 열어 상위 경로, 절대 경로와 링크 경유를 막습니다.

32비트 BMP의 `bgrx_gray`는 기준식 `(29B + 150G + 77R + 128) / 256`과 SIMD 구현을 따로 작성했습니다. 검증기는 24비트 색상 조합을 모두 대조하고 네 번째 바이트가 유지되는지 확인합니다. 검증 대상은 색상 변환 커널이며 파일 헤더와 행 경계는 [별도 검사](native/tests/binary.py)로 확인합니다. 24비트 BMP는 행 패딩을 건너뜁니다. 번역기와 필터는 잘못된 사용법과 입력 형식, 출력 이름 충돌을 `eprint`로 표준 오류에 알리고 `exit(2)`로 끝냅니다. 잘못된 이미지가 파이프로 들어오면 표준 출력은 비어 있습니다.

바이트 버퍼와 컬렉션, 텍스트는 운영체제에서 메모리를 더 받아 성장합니다. `bytes_text(view)`는 UTF-8을 검사한 뒤 독립된 문자열로 복사합니다. `const BGR_WEIGHTS: []u8 = [29,150,77];`처럼 선언한 표는 원소마다 1바이트를 씁니다.

[입출력·슬라이스·상수 표 검사](native/tests/binary.py) · [메모리와 한도](native/docs/memory.md) · [반복문 검사](native/tests/loops.py)

## 결로 다시 빌드하기

Windows·Linux용 ZIP에는 본 컴파일러와 [시드](native/src/seed.gy), 재빌드에 필요한 결 소스와 결 어셈블리가 들어 있습니다. **일반 프로그램은 본 컴파일러로 빌드하세요.** 시드는 컴파일러를 다시 만드는 용도입니다. 시드로 일반 프로그램을 검사하거나 빌드하면 `S507`이 발생할 수 있습니다.

소스 ZIP과 저장소에는 실행 파일이 없습니다. [같은 버전의 플랫폼 ZIP에서 가져온 실행 파일 하나로 시작](native/docs/selfhost.md#from-source-only)하거나 [Preview 44.1에서 전환](native/docs/selfhost.md#preview-441-to-rc1)할 수 있습니다. 재빌드에는 Python, 외부 어셈블러, 링커가 필요하지 않습니다.

아래 명령은 플랫폼 ZIP의 `native`에서 실행하세요. 시드가 만든 `stage`는 본 컴파일러의 기능을 갖추고 있습니다. `stage`가 최적화기를 사용해 본 컴파일러를 다시 빌드하면 같은 버전의 배포본과 바이트 단위로 비교할 수 있습니다. 출력에는 새 파일 이름을 사용하세요.

~~~powershell
.\build\gyeol-seed.exe rebuild -o stage.exe
.\stage.exe rebuild -o optimized.exe
Get-FileHash .\optimized.exe,.\build\gyeol.exe
~~~

~~~sh
chmod +x build/gyeol-seed-linux-x64 build/gyeol-linux-x64
./build/gyeol-seed-linux-x64 rebuild -o stage
./stage rebuild -o optimized
cmp optimized build/gyeol-linux-x64
~~~

[시드와 신뢰 범위](native/docs/selfhost.md) · [Preview 36에서 다시 빌드하기](native/docs/selfhost.md#release-transition-policy) · [이전 릴리스](https://github.com/SakkijarvenPolkka/GyeolNative/releases)

## 계약이 잡아내는 실수

[affine.gy](native/examples/affine.gy)는 세 정수를 받아 곱한 뒤 편향값을 더합니다. 아래는 파일의 첫 번째 함수입니다.

~~~gy
@spec { range0: 0 31 range1: 0 31 range2: 0 63 result: add(mul(x0, x1), x2) }
@machine_contract {
    target: x86_64 max_bytes: 32 max_stack: 0 max_branches: 0
}
fn affine(value:i64, factor:i64, bias:i64)->i64 {
    let product = value * factor;
    return product + bias;
}
~~~

* `@spec`은 인자 세 개의 범위에서 가능한 32 × 32 × 64개 입력을 기준식과 대조합니다. `product - bias`로 잘못 쓰면 `S324`가 발생합니다. 첫 반례는 입력 `[0, 0, 1]`, 기대값 `1`, 실제값 `-1`입니다.
* `@machine_contract`는 생성된 함수의 기계어를 다시 읽습니다. 이 함수는 11바이트, 명령어 4개로 스택 사용과 분기가 모두 0입니다. 크기 상한을 10바이트로 내리면 같은 결과를 계산해도 컴파일이 실패합니다.

두 검사 모두 요청한 조건을 확인할 수 없으면 출력을 중단합니다. 기준식 자체가 의도에 맞는지, 실제 장비에서 얼마나 빠른지는 별도로 확인해야 합니다.

## Pillow의 함수 하나를 바꿔 본 결과

[Pillow](https://pypi.org/project/pillow/) 13.0.0은 RGBA 이미지의 크기를 바꿀 때 색에 투명도를 곱합니다(최근접 보간 제외). 이 일을 하는 C 함수 `rgbA2rgba`만 아래 결 함수로 바꿔 Pillow에 링크했습니다. 공개된 Preview 38을 그대로 썼습니다.

~~~gy
@spec { layout: rgba8 rgb: div(add(mul(c,a),127),255) alpha: a }
@machine_contract {
    target: x86_64 max_bytes: 320 max_stack: 0 max_branches: 8 require_simd: true
}
fn gy_premultiply(row:*mut u8, byte_len:usize)->i32 {
    kernel u8x4 {
        let p:u16x4 = widen(row);
        let a:u16x4 = shuffle(p,3,3,3,3);
        let scale:u16x4 = or_bits(a,lane(3,255));
        let t:u16x4 = add_wrap(mul_lo(p,scale),splat(128));
        return pack_sat(shr_words(add_wrap(shr_words(t,8),t),8));
    }
}
~~~

`@spec`은 `색 × 투명도 / 255`를 반올림한 정의이고, 본문은 Pillow가 쓰는 시프트 계산입니다. 결은 최종 기계어가 65,536가지 색·투명도 조합에서 정의와 일치하는지 확인합니다.

**테스트가 놓친 실수:** 본문의 `128`을 `127`로 잘못 쓰면 128가지 조합에서 결과가 1씩 틀립니다. Pillow의 C 코드에 같은 실수를 넣었더니 소스 묶음의 테스트 5,301개가 모두 통과했습니다. 결은 `S324`로 빌드를 거부하고 반례로 색 `128`, 투명도 `1`, 기대값 `1`, 실제값 `0`을 보여 줍니다. 테스트 이미지가 묶음에 없는 등의 이유로 423개는 건너뛰었습니다. Pillow의 원래 코드는 모든 조합에서 정의와 일치합니다.

| 한 줄 1,920픽셀 | 픽셀당 시간 |
| --- | ---: |
| Pillow C, GCC 13 `-O3` | 1.52 ns |
| Pillow C, Clang 18 `-O3` | 1.14 ns |
| 결 (행 복사 포함) | 0.48 ns |
| SSE2로 직접 쓴 C, GCC 13 `-O3` | 0.46 ns |

2.30 GHz Xeon 한 대에서 15회 측정한 중앙값입니다. Pillow보다 빠른 이유는 SIMD입니다. 직접 쓴 SSE2보다는 조금 느리고, 16픽셀처럼 짧은 행에서는 차이가 더 큽니다(0.66 ns와 0.49 ns). 4K 이미지의 `resize`는 9~20% 빨라졌고 결과 픽셀은 같았습니다.

계산 증명의 범위는 결 함수입니다. Pillow가 행을 복사하고 함수를 부르는 C 코드는 포함하지 않습니다. 이 오브젝트는 Linux x86-64용이므로 ARM64 등에서는 원래 C 함수를 써야 합니다.

## 바로 실행하기

배포 ZIP의 `native` 디렉터리에서 실행하세요. 출력 파일은 새 이름을 사용합니다.

**Windows PowerShell**

~~~powershell
.\build\gyeol.exe dev check examples\affine.gy --json
.\build\gyeol.exe dev build examples\affine.gy -o build\affine.exe
.\build\affine.exe
.\build\gyeol.exe dev proof examples\affine.gy -o build\affine.json
~~~

**Linux x86-64**

~~~sh
./build/gyeol-linux-x64 dev check examples/affine.gy --json
./build/gyeol-linux-x64 dev build examples/affine.gy -o build/affine
./build/affine
./build/gyeol-linux-x64 dev proof examples/affine.gy -o build/affine.json
~~~

실행 결과는 `41`입니다. Linux에서 압축을 푸는 과정에 실행 권한이 사라졌다면 `chmod +x build/gyeol-linux-x64`를 먼저 실행하세요.

## 한 파일에서 프로그램과 커널 만들기

[byte_pipeline.gy](native/examples/byte_pipeline.gy)는 두 바이트 버퍼를 만들고 일반 함수로 채우기·복사·검색·합계를 수행합니다. 중간에 같은 파일의 SIMD 커널을 직접 호출해 첫째와 셋째 채널을 바꿉니다. 실행 결과는 `181`입니다. 같은 파일에서 검증한 함수만 ELF 또는 COFF 오브젝트로 내보낼 수도 있습니다.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" dev check --export examples/byte_pipeline.gy --json
"$cc" dev build examples/byte_pipeline.gy -o build/pipeline
./build/pipeline
"$cc" dev object examples/byte_pipeline.gy -o build/pipeline.o
"$cc" dev header examples/byte_pipeline.gy -o build/pipeline.h
"$cc" dev proof examples/byte_pipeline.gy -o build/pipeline.json
~~~

| 직접 확인할 내용 | 예제 |
| --- | --- |
| 세 입력 채널을 섞고 알파를 보존하는 24비트 검사 | [휘도 변환](native/examples/luma.gy) |
| 부호 있는 입력의 포화 연산과 2바이트 꼬리 처리 | [PCM16](native/examples/pcm_double.gy) |
| 한 번의 호출로 이미지 전체 처리 | [RGBA8](native/examples/premultiply_rgba8.gy) |
| 결로 작성한 작은 번역기와 원본 UTF-8 위치 추적 | [계약 번역기](native/examples/contract_compiler.gy) |

## 현재 범위

GIR1의 블록·연산·값 표와 내부 호출의 인자 목록은 입력에 맞춰 커집니다. 문자열 하나는 최대 4,294,967,295바이트입니다. 컴파일러는 파일 사이 구분자를 포함한 입력 크기를 64비트로 계산합니다. 실제로 읽을 수 있는 크기는 연속해서 확보할 수 있는 주소 공간에 달려 있습니다.

일반 결 함수의 본문과 코드 저장소는 필요한 만큼 확장합니다. 호스트 x86-64에서 먼 주소는 여러 명령으로 계산합니다. 공통 배치와 증분 캐시의 크기·파일 위치는 64비트로 계산합니다. ELF64는 이 배치를 직접 사용합니다. PE32+와 EFI는 최종 출력의 32비트 필드 범위를 검사합니다. 큰 데이터 파일은 [read_bytes_at](native/docs/memory.md#binary-files-and-constant-tables)으로 필요한 범위만 읽습니다. [EFI 예제](native/docs/systems.md)는 여러 파일을 하나의 논리적인 바이트 범위로 읽습니다. [증분 캐시](native/docs/incremental.md#snapshot-size-and-memory)는 파일 크기에 맞게 읽기 버퍼와 체크섬 색인을 정합니다. 코드가 4 MiB 이하이고 모든 함수가 64 KiB 이하이면 Preview 37의 배치를 유지합니다. 독립 스칼라 오브젝트의 검증 범위는 실제 리프 길이로 정합니다. 응용 프로그램과 버퍼 커널은 128 KiB 한도를 유지하며 직접 선언한 기계어 자원 제한도 지켜야 합니다. [입력과 실행 파일의 제약](native/docs/selfhost.md#source-and-image-storage)과 [GIR1의 호출 규약](native/docs/target-v1.md)을 참고하세요.

단독 스칼라 `@spec`에서는 조건마다 같은 형식의 `i64`, `f32`, `f64` 값 두 개를 한 번 비교하고, 모든 경로에서 값을 반환해야 합니다. 부동소수점 비교에서는 두 부호의 0이 서로 같고, 한쪽이라도 NaN이면 `!=`만 참입니다. 입력에 따라 반복 횟수가 달라지는 `for`·`while`과 종료 조건을 둔 직접 재귀·상호 재귀는 컴파일러가 선언 범위 전체에서 유한하게 펼칠 수 있어야 합니다. 순수 보조 함수에도 같은 제약이 적용됩니다. 시프트 횟수는 0~63의 정수 리터럴로 적습니다. 정수 덧셈·뺄셈·곱셈만 쓰면 [다항식 증명](native/examples/polynomial.gy)을 선택할 수 있습니다. 조건부 반환과 비트 연산은 비트벡터 증명으로도 검증합니다. 컴파일러와 재검증기는 연산 그래프의 저장 공간을 필요할 때마다 페이지 단위로 확보합니다. 작업 예산 내에 전체 범위를 검증하지 못하면 산출물을 만들지 않습니다.

SIMD 검사는 지원하는 레이아웃과 각 출력이 의존하는 입력에 한정합니다. 일반 함수 전체에 임의의 성질을 증명할 수는 없습니다. 기계어 계약의 범위는 보고서에 표시된 함수 본문입니다. 호출부와 ABI 변환 비용은 별도입니다.

소스 전용 묶음에서 시작할 때는 신뢰할 수 있는 결 실행 파일 하나가 필요합니다. 선택적인 대조 컴파일과 테스트, 배포 파일 포장에는 Python을 씁니다. 독립 실행 파일은 Windows PE32+와 Linux ELF64, 외부 연동용 오브젝트는 System V AMD64 ELF64와 Windows x64 COFF를 지원합니다.

[개발 안내](native/README.md) · [AI용 언어 가이드](native/GPT.md) · [메모리와 모듈](native/docs/memory.md) · [기계어 계약과 ABI](native/docs/kernel-abi.md) · [코드 생성과 검증](native/docs/backend.md) · [재빌드](native/docs/selfhost.md) · [다음 작업](native/docs/next.md)

현재 구현과 사용 예제는 [native/](native)에서 찾을 수 있습니다. [Preview 11 소스와 사용법](https://github.com/SakkijarvenPolkka/GyeolNative/blob/224e9d46a66a2ca4c6ead5128ea1999d407cc89c/README-preview11.md), [초기 실험 및 원시 측정 자료](https://github.com/SakkijarvenPolkka/GyeolNative/tree/224e9d46a66a2ca4c6ead5128ea1999d407cc89c/native/docs)는 변경 전 커밋에 보관했습니다.

## Contributors

- **ChatGPT (OpenAI)** — AI co-developer; language design,
  compiler implementation, backend development,
  self-hosting, verification, testing, and optimization.
