# 결 · Gyeol

**결은 연산과 기계어 제약을 함께 적는 x86-64 저레벨 언어입니다.** 컴파일러가 레지스터를 배정하고 SSE2 기계어를 직접 만듭니다. 내보낼 함수의 최종 바이트가 계약을 만족해야 파일을 씁니다.

**0.2.0-preview.18-dev** · [개발판 검증 결과](native/docs/preview18.md) · [English guide](native/README.md) · [MIT](LICENSE)

## 연산식과 정확성 검사

[PCM16 예제](native/examples/pcm_double.gy)는 소리의 크기를 두 배로 키우고 부호 있는 16비트 범위를 벗어나면 양 끝값으로 제한합니다. `@spec`은 각 샘플의 기댓값을 수학식으로 정합니다. `kernel`에는 컴파일할 연산을 적습니다.

~~~text
@spec { layout: pcm16 sample: min(32767,max(sub(0,32768),mul(s,2))) }
@machine_contract { target:x86_64 max_bytes:160 max_branches:8 require_simd:true }
fn pcm_double(data:*mut u8, byte_len:usize)->i32 {
    kernel i16 {
        let sample:i16 = load(data);
        return add_sat(sample,sample);
    }
}
~~~

`add_sat`을 `add_wrap`으로 바꿔도 크기와 명령어 수는 135바이트, 33개로 같습니다. 결은 16바이트 본문과 2바이트 꼬리에서 샘플 사이의 독립성을 확인하고 65,536개 입력을 대조합니다. 바뀐 코드는 입력 `16384`에서 기댓값 `32767`과 실제값 `-32768`이 달라 `S324`로 거부됩니다.

## 첫 프로그램 실행하기

[**Windows x64 다운로드**](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.18-dev/Gyeol-0.2.0-preview.18-dev-win64.zip) · [**Linux x64 다운로드**](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.18-dev/Gyeol-0.2.0-preview.18-dev-linux-x64.zip) · [릴리즈 노트](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.18-dev) · [SHA256SUMS](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.18-dev/SHA256SUMS)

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
| 최대 263바이트 | 262바이트, 명령어 62개 |
| 분기 최대 8개 | 분기 8개, 목적지 8개 확인 |
| 스택 프레임 0바이트, 스필 금지 | 명시적 스택 사용 0바이트, 스필 0회 |
| 함수 호출과 힙 할당 금지 | 호출 0회, 힙 할당 0회 |
| SIMD 필수 | SIMD 명령어 37개, 벡터 루프 1개 |

연산식은 XMM0~5를 사용합니다. [수동 어셈블리 예제](native/examples/premultiply_rgba8_asm.gy)와 비교할 때 전체 크기는 1바이트 작고 16바이트 루프의 명령은 19개로 한 개 더 많습니다. `proof.loopBodies`에서 경로별 비용을 확인할 수 있습니다.

`@spec`이 붙은 RGBA8과 PCM16 커널은 의존성과 유한 입력 전수 검사를 통과해야 `arithmetic`이 `exhaustive`가 됩니다. 검사하지 않은 함수는 `unverified`로 남습니다. 내장 검사는 작성한 수학식과 기계어 결과를 대조합니다. 실행 시간은 [별도 측정 기록](native/docs/windows-kernels18.json)에 있습니다.

## 배포 파일과 개발 문서

| 필요한 작업 | 시작점 |
| --- | --- |
| 소스에서 최초 컴파일러 만들기 | [소스 ZIP](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.18-dev/Gyeol-0.2.0-preview.18-dev-src.zip) · [빌드와 테스트](native/README.md#build-from-source) |
| 기존 결 컴파일러로 다음 컴파일러 만들기 | [재빌드 절차](native/docs/selfhost.md) · [Preview 17에서 변경된 점](native/docs/preview18.md) |
| C/C++에서 커널 호출하기 | [RGBA8·PCM16 커널과 C 헤더](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.18-dev/Gyeol-0.2.0-preview.18-dev-kernels.zip) · [메모리와 ABI 규칙](native/docs/kernel-abi.md) |
| 다운로드와 검사 결과 확인하기 | [SHA256SUMS](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.18-dev/SHA256SUMS) · [검증 기록](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.18-dev/verification.json) |
| 이전 버전과 비교하기 | [Preview 17 릴리즈](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.17-dev) · [소스 패치](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.18-dev/Gyeol-0.2.0-preview.18-dev-from-abd0323.patch) |

같은 버전의 결 시드가 있으면 결 소스 64개와 텍스트 입력 5개로 컴파일러를 재빌드할 수 있습니다. 최초 시드를 소스에서 만드는 과정과 오프라인 테스트에는 Python 3.11 이상이 필요합니다.

현재 개발은 [native/](native)에서 진행합니다. [언어 가이드](native/GPT.md) · [진단과 편집](native/docs/editing.md) · [개발 계획](native/docs/next.md) · [이전 Windows 전용 Preview 11 안내](README-preview11.md)
