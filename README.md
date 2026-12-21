# 결 · Gyeol

**0.2.0-preview.20-dev** · [릴리즈 노트](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.20-dev) · [Windows x64](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.20-dev/Gyeol-0.2.0-preview.20-dev-win64.zip) · [Linux x64](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.20-dev/Gyeol-0.2.0-preview.20-dev-linux-x64.zip) · [소스](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.20-dev/Gyeol-0.2.0-preview.20-dev-src.zip) · [MIT](LICENSE)

결은 x86-64 기계어를 직접 생성하는 저레벨 언어입니다. 작성자는 함수가 무엇을 계산할지, 생성된 코드에 어떤 제약을 둘지 따로 적습니다. 결은 두 조건을 각각 검사하고 위반한 소스 위치와 이유를 돌려줍니다. AI가 작성한 코드를 검토할 때도 같은 정보를 쓸 수 있습니다.

## Preview 20에서 바뀐 점

기존 문법을 유지하고 일반 함수와 커널, 생성된 GIR의 중복 코드를 정리했습니다. 세 경로가 같은 타입별 명령 표현과 레지스터 할당 절차를 사용합니다. 계약 검증기는 최종 기계어에서 명령과 분기 목적지를 독립적으로 읽습니다.

일반 함수에서 인자 8개, 지역 변수 32개라는 개수 제한을 걷어냈습니다. [용량 검사](native/tests/scale.py)는 129개 지역 값을 129개 인자로 한 번에 전달하고, 배열과 지역 변수가 같은 프레임을 채우는 경계도 확인합니다. 프레임 확장 공간은 호출당 4,480워드입니다. `main`과 커널은 각 호출 규약을 따릅니다.

[구현과 남은 경계](native/docs/preview20.md) · [Preview 19에서 재빌드하기](native/docs/selfhost.md)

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

신뢰하는 Preview 20 컴파일러가 있으면 결을 빌드하고 재빌드하는 데 외부 언어 도구가 필요하지 않습니다. 소스만으로 최초 시드를 생성하는 절차와 오프라인 검사에는 Python이 남아 있습니다. 독립 실행 파일은 Windows PE32+와 Linux ELF64, 외부 연동용 오브젝트는 System V AMD64 ELF64를 지원합니다.

[개발 안내](native/README.md) · [AI용 언어 가이드](native/GPT.md) · [메모리와 모듈](native/docs/core19.md) · [기계어 계약과 ABI](native/docs/kernel-abi.md) · [통합 범위와 검증](native/docs/preview20.md) · [재빌드](native/docs/selfhost.md) · [다음 작업](native/docs/next.md)

[커널 예제 묶음](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.20-dev/Gyeol-0.2.0-preview.20-dev-kernels.zip) · [Preview 19 기준 패치](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.20-dev/Gyeol-0.2.0-preview.20-dev-from-6caff88.patch) · [검증 기록](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.20-dev/verification.json) · [SHA256SUMS](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.20-dev/SHA256SUMS)

현재 컴파일러는 [native/](native)에서 개발합니다. 저장소 루트의 기존 구현은 [Windows 전용 Preview 11](README-preview11.md)입니다.
