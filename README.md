# 결 · Gyeol

**x86-64 기계어를 직접 생성하고, 완성된 함수가 지정한 조건을 지켰는지 검사하는 저레벨 언어입니다.**

[**Windows x64 다운로드**](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.17-dev/Gyeol-0.2.0-preview.17-dev-win64.zip) · [**Linux x64 다운로드**](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.17-dev/Gyeol-0.2.0-preview.17-dev-linux-x64.zip) · [릴리즈 노트](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.17-dev) · [English guide](native/README.md)

**0.2.0-preview.17-dev** · 개발 프리뷰 · x86-64 / SSE2 · [MIT](LICENSE)

결의 목표는 **이지 어셈블리(Easy Assembly)**입니다. 작성자가 필요한 연산과 허용할 기계어 범위를 정합니다. 컴파일러는 명령어를 인코딩하고, 내보낼 함수의 바이트를 다시 읽어 스택 사용량과 호출, 분기 목적지 등을 검사합니다. 명시한 조건을 위반하거나 검증할 수 없으면 출력을 거부합니다.

## 첫 프로그램 실행하기

운영체제에 맞는 ZIP을 풀고 그 안의 `native` 폴더에서 실행하세요. 배포된 컴파일러로 아래 예제를 빌드하는 데 Python, Node.js, C 컴파일러는 필요 없습니다. 출력 파일이 이미 있으면 새 이름을 사용하세요.

**Windows · PowerShell**

~~~powershell
.\build\gyeol.exe --version
.\build\gyeol.exe build examples\sum.gy -o build\sum.exe
.\build\sum.exe 100
~~~

**Linux · x86-64**

~~~sh
./build/gyeol-linux-x64 --version
./build/gyeol-linux-x64 build examples/sum.gy -o build/sum
./build/sum 100
~~~

[sum.gy](native/examples/sum.gy)는 1부터 100까지 더해 `5050`을 출력합니다. Linux에서 압축을 풀 때 실행 권한이 사라졌다면 `chmod +x build/gyeol-linux-x64`를 먼저 실행하세요.

## 한 프레임을 한 번에 처리하는 커널

[RGBA8 예제](native/examples/premultiply_rgba8.gy)는 호출자가 제공한 이미지의 RGB에 알파를 곱하고 알파는 유지합니다. 16바이트씩 네 픽셀을 처리한 뒤 남은 픽셀은 4바이트씩 처리합니다. 3840×2160 프레임도 함수 한 번으로 처리합니다.

~~~c
int premultiply_rgba8(uint8_t *data, size_t byte_len);
~~~

다음 명령은 함수가 담긴 오브젝트, C 헤더, 기계어 검증 보고서를 각각 만듭니다. Windows에서는 `./build/gyeol-linux-x64` 자리에 `.\build\gyeol.exe`를 사용하세요.

~~~sh
./build/gyeol-linux-x64 object examples/premultiply_rgba8.gy -o build/rgba8.o
./build/gyeol-linux-x64 header examples/premultiply_rgba8.gy -o build/rgba8.h
./build/gyeol-linux-x64 proof examples/premultiply_rgba8.gy -o build/rgba8.json
~~~

두 호스트의 `object` 출력은 **System V AMD64용 ELF64 `.o`**입니다. 내보낸 함수는 결 런타임 없이 호출할 수 있습니다. Windows용 일반 실행 파일은 `build`로 만들 수 있으며, 커널의 Win64 COFF 직접 출력은 아직 지원하지 않습니다.

### 기계어 계약이 확인하는 범위

| [소스의 계약](native/examples/premultiply_rgba8.gy) | 생성된 함수 전체 |
| --- | --- |
| 최대 320바이트 | 263바이트, 명령어 62개 |
| 분기 최대 8개 | 분기 8개, 목적지 8개 확인 |
| 스택 프레임 0바이트, 스필 금지 | 명시적 스택 사용 0바이트, 스필 0회 |
| 함수 호출과 힙 할당 금지 | 호출 0회, 힙 할당 0회 |
| SIMD 필수 | SIMD 명령어 37개, 벡터 루프 1개 |

계약은 기계어의 구조를 검사합니다. **계산 결과와 실행 시간은 따로 검증합니다.** 예를 들어 [별도 레지스터 예제](native/examples/premul.gy)에서 시프트를 8에서 9로 바꿔도 코드 크기는 같습니다. 이 변형은 구조 검사를 통과했지만 색상·알파 65,536쌍 중 7,812쌍에서 오답을 냈습니다. [검증 방법과 결과](native/docs/preview17.md)에서 재현할 수 있습니다.

## 배포본과 개발 문서

| 필요한 작업 | 시작점 |
| --- | --- |
| 소스와 예제를 포함한 전체 배포본 사용 | [Windows x64](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.17-dev/Gyeol-0.2.0-preview.17-dev-win64.zip) · [Linux x64](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.17-dev/Gyeol-0.2.0-preview.17-dev-linux-x64.zip) |
| 기존 결 컴파일러로 다음 컴파일러 만들기 | [최소 네이티브 키트](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.17-dev/Gyeol-0.2.0-preview.17-dev-native.zip) · [재빌드 절차](native/docs/selfhost.md) |
| 소스에서 최초 컴파일러 만들기 | [소스 ZIP](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.17-dev/Gyeol-0.2.0-preview.17-dev-src.zip) · [빌드와 테스트](native/README.md#build-from-source) |
| C/C++에서 커널 호출하기 | [RGBA8 예제 묶음](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.17-dev/Gyeol-0.2.0-preview.17-dev-rgba8.zip) · [메모리와 ABI 규칙](native/docs/kernel-abi.md) |
| 다운로드 검증 | [SHA256SUMS](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.17-dev/SHA256SUMS) · [검증 기록](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.17-dev/verification.json) |

결 시드가 있으면 결 소스 64개와 텍스트 입력 5개로 컴파일러를 재빌드할 수 있습니다. 최초 시드를 소스에서 만드는 과정과 오프라인 테스트에는 Python 3.11 이상이 필요합니다.

현재 개발은 [native/](native)에서 진행합니다. [언어 가이드](native/GPT.md) · [진단과 편집](native/docs/editing.md) · [개발 계획](native/docs/next.md) · [이전 Windows 전용 Preview 11 안내](README-preview11.md)
