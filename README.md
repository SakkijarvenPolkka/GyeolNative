# 결 · Gyeol

**0.2.0-preview.27-dev** · [변경 내역](native/docs/changes.md) · [배포본](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.27-dev) · [MIT](LICENSE)

결은 독립적인 x86-64 저수준 언어입니다. 시드와 컴파일러를 결 자체와 결 어셈블리로 구현했습니다. 목표는 이 기반 위에 고수준 언어를 처음부터 쌓는 것입니다. AI가 작성한 저수준 코드를 사람이 검토할 수 있도록, 지원하는 함수에서는 `@spec`으로 계산 결과를 지정하고 `@machine_contract`로 기계어 자원을 제한합니다. 새 문법을 늘리기 전에 일반 코드에서 같은 계산을 다르게 써도 결과와 오류 위치가 유지되는지 확인합니다.

## 다운로드

[Windows x64](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.27-dev/Gyeol-0.2.0-preview.27-dev-win64.zip) · [Linux x64](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.27-dev/Gyeol-0.2.0-preview.27-dev-linux-x64.zip) · [소스](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.27-dev/Gyeol-0.2.0-preview.27-dev-src.zip) · [BMP 필터](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.27-dev/Gyeol-0.2.0-preview.27-dev-bmp.zip)

[커널과 헤더](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.27-dev/Gyeol-0.2.0-preview.27-dev-kernels.zip) · [선택형 개발 도구](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.27-dev/Gyeol-0.2.0-preview.27-dev-tools.zip) · [재검증 자료](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.27-dev/Gyeol-0.2.0-preview.27-dev-verification.zip) · [검증 기록](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.27-dev/verification.json) · [SHA256SUMS](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.27-dev/SHA256SUMS)

## 결로 만든 작은 컴파일러

[frontend.gy](native/examples/frontend.gy)는 변수 바인딩, 함수 호출, 조건부 반환이 있는 작은 언어를 결의 중간 표현인 GIR1으로 번역합니다. 정의보다 앞에서 함수를 호출하거나 두 함수가 서로를 호출할 수 있습니다. 잘못된 이름이나 연산을 진단할 때는 원본 소스의 바이트 위치를 표시합니다.

[예제 입력](native/docs/changes.md#try-the-complete-path)을 `src/app.lang`으로 저장하고 `native` 디렉터리에서 다음 명령을 실행하세요. 입력값 `-22`에 대해 마지막 줄은 `42`를 출력합니다. `src`와 `build` 디렉터리가 있어야 합니다.

~~~powershell
.\build\gyeol.exe build examples\frontend.gy -o build\translate.exe
.\build\translate.exe src/app.lang build/app.gir
.\build\gyeol.exe build build\app.gir -o build\app.exe
.\build\app.exe -22
~~~

~~~sh
./build/gyeol-linux-x64 build examples/frontend.gy -o build/translate
./build/translate src/app.lang build/app.gir
./build/gyeol-linux-x64 build build/app.gir -o build/app
./build/app -22
~~~

GIR1은 모듈당 최대 512개 기본 블록을 여러 함수가 나눠 씁니다. 재귀 호출이 스택 예산을 초과하면 `R004`로 중단합니다. [실행 검사](native/tests/frontend.py)에서 번역 결과와 직접 계산한 값을 대조합니다.

## 파일과 파이프 사용하기

결 컴파일러와 소형 시드, 기록 도구, 생성된 실행 파일은 외부 언어 런타임을 요구하지 않습니다. Linux에서는 시스템 호출을 사용하고 Windows에서는 운영체제의 파일·메모리·프로세스 API를 사용합니다. Python 검증·배포 도구와 C·C++ 대조 코드는 선택형 개발 도구에 따로 담았습니다. 해당 묶음의 `native/`를 같은 버전의 소스 또는 플랫폼 묶음에 복사하면 됩니다.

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

바이트 버퍼와 컬렉션은 필요할 때 운영체제에서 메모리를 더 받아 기존 뷰의 주소를 유지합니다. `const BGR_WEIGHTS: []u8 = [29,150,77];`처럼 선언한 표는 원소마다 1바이트를 씁니다. `const T = [...];`의 정수 표도 입력 토큰 범위까지 저장할 수 있습니다. [메모리 문서](native/docs/memory.md)에 남은 형식별 한도와 오류 처리를 정리했습니다.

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

[시드와 신뢰 범위](native/docs/selfhost.md) · [Preview 26에서 다시 빌드하기](native/docs/selfhost.md#release-transition-policy) · [이전 릴리스](https://github.com/SakkijarvenPolkka/GyeolNative/releases)

## 계약이 잡아내는 실수

[affine.gy](native/examples/affine.gy)는 세 정수를 받아 곱한 뒤 편향값을 더합니다. 아래는 파일의 첫 번째 함수입니다.

~~~gy
@spec { result: add(mul(x0, x1), x2) }
@machine_contract {
    target: x86_64 max_bytes: 32 max_stack: 0 max_branches: 0
    range0: 0 31 range1: 0 31 range2: 0 63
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

[byte_pipeline.gy](native/examples/byte_pipeline.gy)는 두 바이트 버퍼를 만들고 일반 함수로 채우기·복사·검색·합계를 수행합니다. 중간에 같은 파일의 SIMD 커널을 직접 호출해 첫째와 셋째 채널을 바꿉니다. 실행 결과는 `181`입니다. 같은 파일에서 검증한 함수만 ELF 오브젝트로 내보낼 수도 있습니다.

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

일반 정수 함수의 전수 검사는 분기·호출이 없는 순수 연산과 최대 65,536개 입력 조합을 지원합니다. SIMD 검사는 지원하는 레이아웃과 각 출력이 의존하는 입력에 한정합니다. 일반 함수 전체에 임의의 성질을 증명할 수는 없습니다. 기계어 계약의 범위는 보고서에 표시된 함수 본문입니다. 호출부와 ABI 변환 비용은 별도입니다.

소스 전용 묶음에서 시작할 때는 신뢰할 수 있는 결 실행 파일 하나가 필요합니다. 선택적인 대조 컴파일과 테스트, 배포 파일 포장에는 Python을 씁니다. 독립 실행 파일은 Windows PE32+와 Linux ELF64, 외부 연동용 오브젝트는 System V AMD64 ELF64를 지원합니다.

[개발 안내](native/README.md) · [AI용 언어 가이드](native/GPT.md) · [메모리와 모듈](native/docs/memory.md) · [기계어 계약과 ABI](native/docs/kernel-abi.md) · [코드 생성과 검증](native/docs/backend.md) · [재빌드](native/docs/selfhost.md) · [다음 작업](native/docs/next.md)

현재 구현과 사용 예제는 [native/](native)에서 찾을 수 있습니다. [Preview 11 소스와 사용법](https://github.com/SakkijarvenPolkka/GyeolNative/blob/224e9d46a66a2ca4c6ead5128ea1999d407cc89c/README-preview11.md), [초기 실험 및 원시 측정 자료](https://github.com/SakkijarvenPolkka/GyeolNative/tree/224e9d46a66a2ca4c6ead5128ea1999d407cc89c/native/docs)는 변경 전 커밋에 보관했습니다.
