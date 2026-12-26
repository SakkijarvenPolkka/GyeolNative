# 결(Gyeol) 프로그래밍 언어

**0.2.0-preview.35-dev** · [변경 내역](native/docs/changes.md) · [배포본](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.35-dev) · [MIT](LICENSE)

**결**(Gyeol)은 x86-64, ARM64, RISC-V 기계어를 직접 생성하는 저수준 프로그래밍 언어이자 네이티브 컴파일러입니다. Windows와 Linux 실행 파일을 만들고, 운영체제 없이 동작하는 이미지도 만듭니다. 시드와 컴파일러를 결 자체와 결 어셈블리로 구현했습니다. 목표는 이 기반 위에 고수준 언어를 처음부터 쌓는 것입니다. AI가 작성한 저수준 코드를 사람이 검토할 수 있도록, 지원하는 함수에서는 `@spec`으로 계산 결과를 지정하고 `@machine_contract`로 기계어 자원을 제한합니다. 새 문법을 늘리기 전에 일반 코드에서 같은 계산을 다르게 써도 결과와 오류 위치가 유지되는지 확인합니다.

*Gyeol (결) is a low-level programming language with a self-hosted native compiler for x86-64, ARM64 and RISC-V. [Read this in English](native/README.md).*

## 다운로드

[Windows x64](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.35-dev/Gyeol-0.2.0-preview.35-dev-win64.zip) · [Linux x64](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.35-dev/Gyeol-0.2.0-preview.35-dev-linux-x64.zip) · [소스](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.35-dev/Gyeol-0.2.0-preview.35-dev-src.zip) · [BMP 필터](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.35-dev/Gyeol-0.2.0-preview.35-dev-bmp.zip)

[커널과 헤더](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.35-dev/Gyeol-0.2.0-preview.35-dev-kernels.zip) · [선택형 개발 도구](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.35-dev/Gyeol-0.2.0-preview.35-dev-tools.zip) · [재검증 자료](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.35-dev/Gyeol-0.2.0-preview.35-dev-verification.zip) · [검증 기록](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.35-dev/verification.json) · [SHA256SUMS](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.35-dev/SHA256SUMS)

## Windows 프로그램에서 결 함수 호출하기

[세 정수로 곱셈과 덧셈을 하는 함수](native/examples/affine.gy)를 Windows x64 오브젝트로 내보낼 수 있습니다. `native`에서 다음 명령을 실행하세요.

~~~powershell
.\build\gyeol.exe object examples\affine.gy -o build\affine.obj --target windows-x64
.\build\gyeol.exe header examples\affine.gy -o build\affine.h --target windows-x64
.\build\gyeol.exe proof examples\affine.gy -o build\affine.json --target windows-x64
~~~

[호출 예제](native/docs/kernel-abi.md#call-a-gyeol-function-from-windows)에서 `affine(12, 3, 5)`의 결과는 `41`입니다. 커널 묶음의 `win64/`에 Windows용 오브젝트와 헤더, 검증 기록이 함께 들어 있습니다. 대상을 생략하면 어느 운영체제에서든 System V용 ELF가 생성됩니다.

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

[센서 예제](native/examples/device/samples.gy)는 16비트 측정값을 앞선 값과의 차이로 바꿉니다. 같은 함수를 Windows·Linux 프로그램에서 호출하거나 ARM64·RISC-V 가상 보드에 올릴 수 있습니다. `native`에서 다음 명령으로 실행 파일과 보드 이미지를 만듭니다.

~~~sh
./build/gyeol-linux-x64 build-many -o build/samples examples/device/samples.gy examples/device/host.gy
./build/samples
./build/gyeol-linux-x64 build-many -o build/arm.bin examples/device/samples.gy examples/device/virt-arm64.gy --target bare-arm64
~~~

Windows에서는 `build/gyeol.exe`로 같은 보드 이미지를 생성할 수 있습니다. 일반 프로그램은 `42`를 출력합니다. 가상 보드는 값이 42인 바이트 하나와 줄바꿈을 전송합니다. [기기별 빌드와 QEMU 실행](native/docs/systems.md)에 메모리 배치와 진입 조건을 설명했습니다.

`bare-x64`, `bare-arm64`, `bare-rv64`는 정수와 포인터 연산을 지원하며, 호출자가 스택을 준비하거나 `@boot`로 스택의 시작 주소를 정합니다. `uefi-x64`는 [UEFI 응용 프로그램](native/examples/device/efi.gy)을 만듭니다. 문자열, 컬렉션과 파일 서비스는 Windows·Linux x64에서 사용합니다.

[QEMU 전용 페이지 할당 예제](native/docs/systems.md#taking-pages-after-exitbootservices-in-qemu)는 펌웨어가 알려 준 크기로 메모리 지도를 읽고 `ExitBootServices` 성공 후 4KiB 페이지를 할당합니다. 이 예제는 펌웨어로 돌아가지 않으므로 가상 머신에서만 실행하세요.

`@unsafe` 함수는 지정한 주소를 직접 읽고 쓰거나 인라인 어셈블리를 실행할 수 있습니다. 이 영역에서는 주소, 정렬, 수명과 레지스터 규약을 작성자가 책임집니다. `@spec`과 `@machine_contract`가 원시 포인터나 임의의 명령을 검증해 주지는 않습니다.

## 결 본체의 표기

30부터 함수의 매개변수마다 타입을 쓰고 반환 타입을 명시합니다. 값을 돌려주지 않는 함수는 `->unit`을 씁니다. 단순 문장은 세미콜론으로 끝내고 대입에는 `=`을 씁니다.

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
./build/gyeol-linux-x64 build examples/frontend.gy -o build/translate
./build/translate examples/contrast.txt build/contrast.gir
./build/gyeol-linux-x64 proof build/contrast.gir -o build/contrast.json
./build/gyeol-linux-x64 build build/contrast.gir -o build/contrast
./build/contrast 10752
~~~

~~~powershell
.\build\gyeol.exe build examples\frontend.gy -o build\translate.exe
.\build\translate.exe examples/contrast.txt build/contrast.gir
.\build\gyeol.exe proof build\contrast.gir -o build\contrast.json
.\build\gyeol.exe build build\contrast.gir -o build\contrast.exe
.\build\contrast.exe 10752
~~~

`10752`는 16진수로 `0x2A00`입니다. 두 바이트의 차이는 `42`입니다. 예제 사본에서 `a - b`를 `a + b`로 바꾸고 다른 이름으로 다시 번역한 뒤 `proof` 또는 `build`를 실행하면 `S324`가 발생합니다. 첫 반례는 입력 `[1, 1]`, 기대값 `0`, 실제값 `2`입니다. 검증 범위는 `distance`이며 호출부의 반복문은 [실행 검사](native/tests/frontend.py)에서 확인합니다.

상위 언어는 `if`, `else if`, `while`, `for i in 0..n`과 비트 연산을 지원합니다. [연결된 GIR](native/docs/target-v1.md#embedded-declarations)을 GIB로 묶으면 함수 이름과 계약 선언이 보존됩니다. `&&`와 `||`는 필요한 피연산자만 평가합니다. 바이트 버퍼에 `300`을 쓰는 경로를 실행하면 원본 위치를 가리키는 `R007`로 멈춥니다.

[같은 과제 여섯 개](native/bench/frontends.py)의 완성된 소스는 `o200k_base` 기준 결 462토큰, 상위 언어 426토큰이었습니다. 29보다 본체는 19토큰 늘었고 상위 언어는 같습니다. [측정 방법과 결과](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.31-dev/native/docs/changes.md#what-the-token-counts-measure)에 과제별 수치를 공개했습니다. [별도 모델 실험](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.31-dev/native/docs/changes.md#model-trial)에서 첫 시도와 재시도를 비교했습니다. GPT의 추론 토큰 절감 여부는 아직 알 수 없습니다.

## 파일과 파이프 사용하기

결 컴파일러와 소형 시드, 기록 도구, 외부 함수를 선언하지 않은 실행 파일은 외부 언어 런타임을 요구하지 않습니다. Linux에서는 시스템 호출을 사용하고 Windows에서는 운영체제의 파일·메모리·프로세스 API를 사용합니다. Python 검증·배포 도구와 C·C++ 대조 코드는 선택형 개발 도구에 따로 담았습니다. 해당 묶음의 `native/`를 같은 버전의 소스 또는 플랫폼 묶음에 복사하면 됩니다.

[결로 작성한 BMP 필터](native/examples/bmp.gy)는 24비트와 32비트 비압축 BMP의 색상만 회색조로 바꿉니다. `native`에서 실행하세요. 아래 예시는 `src/input.bmp`와 `build` 디렉터리가 있는 상태를 가정합니다. 같은 이름의 출력 파일이 있으면 원본을 보존합니다.

~~~powershell
.\build\gyeol.exe build examples\bmp.gy -o build\bmp.exe
.\build\bmp.exe src/input.bmp build/gray.bmp
~~~

~~~sh
./build/gyeol-linux-x64 build examples/bmp.gy -o build/bmp
./build/bmp src/input.bmp build/gray.bmp
./build/bmp < src/input.bmp > build/stream.bmp
~~~

인자 없이 실행하면 `stdin_bytes()`로 끝까지 읽고 `write_bytes(file)`로 변환한 바이트만 내보냅니다. 셸의 `>`는 기존 파일을 덮어쓸 수 있으므로 새 파일 이름을 사용하세요. 파일 API는 각 디렉터리를 핸들로 열어 상위 경로, 절대 경로와 링크 경유를 막습니다.

32비트 BMP의 `bgrx_gray`는 기준식 `(29B + 150G + 77R + 128) / 256`과 SIMD 구현을 따로 작성했습니다. 검증기는 24비트 색상 조합을 모두 대조하고 네 번째 바이트가 유지되는지 확인합니다. 검증 대상은 색상 변환 커널이며 파일 헤더와 행 경계는 [별도 검사](native/tests/binary.py)로 확인합니다. 24비트 BMP는 행 패딩을 건너뜁니다. 번역기와 필터는 잘못된 사용법과 입력 형식, 출력 이름 충돌을 `eprint`로 표준 오류에 알리고 `exit(2)`로 끝냅니다. 잘못된 이미지가 파이프로 들어오면 표준 출력은 비어 있습니다.

바이트 버퍼와 컬렉션, 텍스트는 운영체제에서 메모리를 더 받아 성장합니다. `bytes_text(view)`는 UTF-8을 검사한 뒤 독립된 문자열로 복사합니다. `const BGR_WEIGHTS: []u8 = [29,150,77];`처럼 선언한 표는 원소마다 1바이트를 씁니다.

[입출력·슬라이스·상수 표 검사](native/tests/binary.py) · [메모리와 한도](native/docs/memory.md) · [반복문 검사](native/tests/loops.py)

## 결로 다시 빌드하기

결로 작성한 [시드 컴파일러](native/src/seed.gy)가 자신과 본 컴파일러를 빌드합니다. Windows와 Linux 실행용 묶음에는 결 소스, 결 어셈블리와 실행 파일이 들어 있습니다. 소스만 받은 경우 처음 실행할 신뢰된 결 시드 또는 이전 버전의 컴파일러가 필요합니다. 재빌드에는 Python, 외부 어셈블러, 링커가 필요하지 않습니다.

배포본을 풀고 `native`에서 실행하세요. 첫 단계는 시드의 단순한 코드 생성기를 사용합니다. 두 번째 단계는 결의 최적화기를 사용합니다.

~~~powershell
.\build\gyeol-seed.exe rebuild -o stage.exe
.\stage.exe rebuild -o optimized.exe
Get-FileHash .\optimized.exe,.\build\gyeol.exe
~~~

~~~sh
./build/gyeol-seed-linux-x64 rebuild -o stage
./stage rebuild -o optimized
cmp optimized build/gyeol-linux-x64
~~~

[시드와 신뢰 범위](native/docs/selfhost.md) · [Preview 34에서 다시 빌드하기](native/docs/selfhost.md#release-transition-policy) · [이전 릴리스](https://github.com/SakkijarvenPolkka/GyeolNative/releases)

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

## 바로 실행하기

배포 ZIP의 `native` 디렉터리에서 실행하세요. 출력 파일은 새 이름을 사용합니다.

**Windows PowerShell**

~~~powershell
.\build\gyeol.exe check examples\affine.gy --json
.\build\gyeol.exe build examples\affine.gy -o build\affine.exe
.\build\affine.exe
.\build\gyeol.exe proof examples\affine.gy -o build\affine.json
~~~

**Linux x86-64**

~~~sh
./build/gyeol-linux-x64 check examples/affine.gy --json
./build/gyeol-linux-x64 build examples/affine.gy -o build/affine
./build/affine
./build/gyeol-linux-x64 proof examples/affine.gy -o build/affine.json
~~~

실행 결과는 `41`입니다. Linux에서 압축을 푸는 과정에 실행 권한이 사라졌다면 `chmod +x build/gyeol-linux-x64`를 먼저 실행하세요.

## 한 파일에서 프로그램과 커널 만들기

[byte_pipeline.gy](native/examples/byte_pipeline.gy)는 두 바이트 버퍼를 만들고 일반 함수로 채우기·복사·검색·합계를 수행합니다. 중간에 같은 파일의 SIMD 커널을 직접 호출해 첫째와 셋째 채널을 바꿉니다. 실행 결과는 `181`입니다. 같은 파일에서 검증한 함수만 ELF 또는 COFF 오브젝트로 내보낼 수도 있습니다.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" check --export examples/byte_pipeline.gy --json
"$cc" build examples/byte_pipeline.gy -o build/pipeline
./build/pipeline
"$cc" object examples/byte_pipeline.gy -o build/pipeline.o
"$cc" header examples/byte_pipeline.gy -o build/pipeline.h
"$cc" proof examples/byte_pipeline.gy -o build/pipeline.json
~~~

| 직접 확인할 내용 | 예제 |
| --- | --- |
| 세 입력 채널을 섞고 알파를 보존하는 24비트 검사 | [휘도 변환](native/examples/luma.gy) |
| 부호 있는 입력의 포화 연산과 2바이트 꼬리 처리 | [PCM16](native/examples/pcm_double.gy) |
| 한 번의 호출로 이미지 전체 처리 | [RGBA8](native/examples/premultiply_rgba8.gy) |
| 결로 작성한 작은 번역기와 원본 UTF-8 위치 추적 | [계약 번역기](native/examples/contract_compiler.gy) |

## 현재 범위

GIR1의 블록·연산·값 표와 내부 호출의 인자 목록은 입력에 맞춰 커집니다. 문자열 하나의 길이는 최대 4,294,967,295바이트이며 구분자를 포함한 컴파일 입력 합계는 2,147,483,646바이트까지입니다. 일반 결 함수의 코드 한도는 함수당 64 KiB, 코드 섹션 전체 4 MiB입니다. [입력과 실행 파일의 제약](native/docs/selfhost.md#source-and-image-storage)과 [GIR1의 호출 규약](native/docs/target-v1.md)을 참고하세요.

일반 정수 함수의 전수 검사는 분기·호출이 없는 순수 연산과 최대 65,536개 입력 조합을 지원합니다. 덧셈·뺄셈·곱셈만 쓰는 경우 [다항식 검증](native/examples/polynomial.gy)으로 더 넓은 범위를 증명할 수 있습니다. SIMD 검사는 지원하는 레이아웃과 각 출력이 의존하는 입력에 한정합니다. 일반 함수 전체에 임의의 성질을 증명할 수는 없습니다. 기계어 계약의 범위는 보고서에 표시된 함수 본문입니다. 호출부와 ABI 변환 비용은 별도입니다.

소스 전용 묶음에서 시작할 때는 신뢰할 수 있는 결 실행 파일 하나가 필요합니다. 선택적인 대조 컴파일과 테스트, 배포 파일 포장에는 Python을 씁니다. 독립 실행 파일은 Windows PE32+와 Linux ELF64, 외부 연동용 오브젝트는 System V AMD64 ELF64와 Windows x64 COFF를 지원합니다.

[개발 안내](native/README.md) · [AI용 언어 가이드](native/GPT.md) · [메모리와 모듈](native/docs/memory.md) · [기계어 계약과 ABI](native/docs/kernel-abi.md) · [코드 생성과 검증](native/docs/backend.md) · [재빌드](native/docs/selfhost.md) · [다음 작업](native/docs/next.md)

현재 구현과 사용 예제는 [native/](native)에서 찾을 수 있습니다. [Preview 11 소스와 사용법](https://github.com/SakkijarvenPolkka/GyeolNative/blob/224e9d46a66a2ca4c6ead5128ea1999d407cc89c/README-preview11.md), [초기 실험 및 원시 측정 자료](https://github.com/SakkijarvenPolkka/GyeolNative/tree/224e9d46a66a2ca4c6ead5128ea1999d407cc89c/native/docs)는 변경 전 커밋에 보관했습니다.

## Contributors

- **ChatGPT (OpenAI)** — AI co-developer; language design,
  compiler implementation, backend development,
  self-hosting, verification, testing, and optimization.
