# 결 · Gyeol

**0.2.0-preview.24-dev** · [릴리즈 노트](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.24-dev) · [Windows x64](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.24-dev/Gyeol-0.2.0-preview.24-dev-win64.zip) · [Linux x64](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.24-dev/Gyeol-0.2.0-preview.24-dev-linux-x64.zip) · [소스](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.24-dev/Gyeol-0.2.0-preview.24-dev-src.zip) · [MIT](LICENSE)

결은 x86-64 실행 파일과 기계어 계약을 검사할 수 있는 네이티브 함수를 만드는 언어입니다. 작성자는 함수가 무엇을 계산할지, 생성된 코드에 어떤 제약을 둘지 따로 적습니다. 결은 두 조건을 각각 검사하고 위반한 소스 위치와 이유를 돌려줍니다. AI가 작성한 코드를 검토할 때도 같은 정보를 쓸 수 있습니다.

## Preview 24에서 바뀐 점

일반 바이트 반복문의 코드 생성을 개선했습니다. 다음 함수는 기존 문법 그대로 작성합니다.

~~~gy
fn sum(data:[]u8)->i64 {
    var total = 0;
    for i in 0..array_len(data) { total += data[i]; }
    return total;
}
~~~

컴파일러가 서로 다른 반복을 함께 계산해도 안전한지 검사합니다. 위 코드는 SSE2로 16바이트씩 합산하고, 남은 바이트는 하나씩 더합니다. 같은 분석을 뺄셈과 비트 연산, 바이트 복사와 변환에도 적용합니다. 범위가 맞지 않으면 기존 코드가 처음부터 실행돼 원래 오류 위치를 유지합니다.

[최적화 조건과 재현 방법](native/docs/changes.md) · [일반 코드와 C 비교](native/bench/memory.py) · [반복문 회귀 검사](native/tests/loops.py)

## 결로 다시 빌드하기

결로 작성한 [시드 컴파일러](native/src/seed.gy)가 자신과 본 컴파일러를 빌드합니다. Windows와 Linux 실행용 묶음에는 결 소스, 결 어셈블리와 실행 파일이 들어 있습니다. Python, 외부 어셈블러, 링커가 설치돼 있지 않아도 됩니다.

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

[시드와 신뢰 범위](native/docs/selfhost.md) · [Preview 23에서 다시 빌드하기](native/docs/selfhost.md#release-transition-policy) · [이전 릴리스](https://github.com/SakkijarvenPolkka/GyeolNative/releases)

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

[커널 예제 묶음](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.24-dev/Gyeol-0.2.0-preview.24-dev-kernels.zip) · [Preview 23 기준 패치](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.24-dev/Gyeol-0.2.0-preview.24-dev-from-1b73f44.patch) · [검증 기록](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.24-dev/verification.json) · [SHA256SUMS](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.24-dev/SHA256SUMS)

현재 구현과 사용 예제는 [native/](native)에서 찾을 수 있습니다. [Preview 11 소스와 사용법](https://github.com/SakkijarvenPolkka/GyeolNative/blob/224e9d46a66a2ca4c6ead5128ea1999d407cc89c/README-preview11.md), [초기 실험 및 원시 측정 자료](https://github.com/SakkijarvenPolkka/GyeolNative/tree/224e9d46a66a2ca4c6ead5128ea1999d407cc89c/native/docs)는 변경 전 커밋에 보관했습니다.
