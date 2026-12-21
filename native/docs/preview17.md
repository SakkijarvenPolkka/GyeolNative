# 결 Preview 17 개발 결정과 검증 기록

> 이 문서는 Preview 17 당시의 기록입니다. 현재 [Preview 18](preview18.md)에서 같은 파일명의 RGBA8 예제는 연산식으로 바뀌었습니다. [수동 어셈블리 대조군](../examples/premultiply_rgba8_asm.gy)에는 새 기준식이 붙어 있습니다.

**결의 목표는 AI와 사람이 저레벨 연산을 쓰고, 최종 기계어에 걸어 둔 조건을 검사할 수 있게 하는 것이다.** 첫 적용 대상은 한 번의 호출로 RGBA8 프레임을 제자리에서 처리하는 독립 함수다. 버전은 `0.2.0-preview.17-dev`이며, 이 기록은 Windows x64 작업본을 기준으로 한다.

## 결이 직접 맡는 일

기존 결 시드가 64개 결 소스와 5개 텍스트 입력을 읽어 다음 컴파일러를 만든다. OS 진입부와 명령행 처리는 저장소에 있는 호스트 어셈블리에서 조립한다. 이 경로에서 다른 언어의 컴파일러, 어셈블러, 링커를 호출하지 않는다. 최초 시드를 소스만으로 만드는 기존 경로와 오프라인 검증에는 Python이 남아 있다. 일반 응용 프로그램용 기계어 조각과 템플릿도 남아 있다.

커널은 별도 경로에서 System V AMD64 호출 규약의 ELF64 재배치 오브젝트, C 헤더, 검증 보고서를 생성한다. 커널의 기계어에는 외부 심볼 참조나 결 런타임 호출이 없다. C와 C++은 검증에 사용한 호출자다. ABI와 오브젝트 구성은 [AMD64 호출 규약](https://uclibc.org/docs/psABI-x86_64.pdf#page=18), [ELF 섹션](https://gabi.xinuos.com/elf/03-sheader.html), [ELF 심볼 표](https://gabi.xinuos.com/elf/05-symtab.html)를 따른다.

## 첫 사용 사례

```c
int premultiply_rgba8(uint8_t *data, size_t byte_len);
```

호출자는 RGBA 순서의 쓰기 가능한 연속 메모리를 호출이 끝날 때까지 독점한다. 길이는 바이트 수다. 길이가 0이면 널 포인터도 허용한다. 양수 길이에 널 포인터가 들어오거나 끝 주소가 넘치거나 길이가 4의 배수가 아니면, 메모리에 접근하기 전에 1을 반환한다. 정상 완료는 0이다. 주소가 실제로 매핑되어 있고 전달한 길이만큼 유효한지는 호출자의 책임이다.

한 번에 네 픽셀을 처리하고 남은 픽셀은 하나씩 계산한다. 각 채널의 기준식은 정수 나눗셈 `(color * alpha + 127) / 255`다. 알파는 유지한다. 아래 코드는 사용자가 지정한 기계어 조건이 실제 함수 전체에 적용되는 예다.

```text
// One in-place RGBA8 slice. Preserve alpha and round RGB to nearest.
// For t = c*a+128, the high half of t*257 gives (c*a+127)/255.
@machine_contract {
    target: x86_64
    max_bytes: 320
    max_stack: 0
    max_branches: 8
    allow_calls: false
    allow_spill: false
    allow_heap: false
    require_simd: true
}
fn premultiply_rgba8(data:*mut u8, byte_len:usize)->i32 {
    asm bytes {
        init {
            pxor xmm5, xmm5;
            pcmpeqw xmm4, xmm4;
            psrlw xmm4, 15;
            movdqa xmm6, xmm4;
            psllw xmm6, 8;
            por xmm6, xmm4;
            psllw xmm4, 7;
            pcmpeqw xmm3, xmm3;
            psllq xmm3, 48;
            psrlw xmm3, 8;
        }
        loop 16 {
            ld v128 xmm0, data, 0;
            movdqa xmm1, xmm0;
            punpcklbw xmm0, xmm5;
            punpckhbw xmm1, xmm5;
            pshuflw xmm2, xmm0, 255;
            pshufhw xmm2, xmm2, 255;
            pshuflw xmm7, xmm1, 255;
            pshufhw xmm7, xmm7, 255;
            por xmm2, xmm3;
            por xmm7, xmm3;
            pmullw xmm0, xmm2;
            pmullw xmm1, xmm7;
            paddw xmm0, xmm4;
            paddw xmm1, xmm4;
            pmulhuw xmm0, xmm6;
            pmulhuw xmm1, xmm6;
            packuswb xmm0, xmm1;
            st v128 data, 0, xmm0;
        }
        loop 4 {
            ld u32 xmm0, data, 0;
            punpcklbw xmm0, xmm5;
            pshuflw xmm2, xmm0, 255;
            por xmm2, xmm3;
            pmullw xmm0, xmm2;
            paddw xmm0, xmm4;
            pmulhuw xmm0, xmm6;
            packuswb xmm0, xmm0;
            st u32 data, 0, xmm0;
        }
        ret;
    }
}
```

`asm bytes`는 제자리 슬라이스 한 개만 받는다. `init`의 레지스터는 루프에서 읽기 전용이다. 각 루프는 1~64바이트 사이의 2의 거듭제곱 간격으로 전진한다. 간격은 순차적으로 작아진다. 마지막 간격이 허용 길이의 단위다. 매 반복에서 읽기를 먼저 끝내고, 처음부터 끝까지 한 번씩 순서대로 쓴다. 즉시값 변위와 접근 폭의 합은 간격을 넘지 못한다. `u8`, `u16`, `u32`는 여기서 메모리 접근 폭이다. `eax`에 읽은 좁은 정수는 0으로 확장하고, 저장할 때는 지정한 하위 비트만 쓴다. 16바이트 `v128`은 비정렬 접근을 허용한다.

## 무엇을 검사했는가

| 검증 층 | 이번 결과 | 보장 범위 |
|---|---|---|
| 타입과 제어 흐름 | 폭, 주소 증가, 반복 간격, 초기화, 저장 범위 검사 | 호출자가 준 길이 안의 접근 |
| 최종 기계어 | 함수 전체 263바이트, 명령 62개, 분기 8개, 벡터 루프 1개, 전체 루프 2개 | 기계어의 구조와 명시한 자원 한도 |
| 독립 계산 대조 | 65,536개 색상·알파 조합을 네 위치로 회전, 4K 전체 바이트 일치 | 실행한 입력 집합 |
| 접근 경계 | 정렬·길이 8,320건, 보호 페이지 2,242건, 잘못된 포인터 2건 통과 | 실행한 경계 조건 |
| C 호출 검증 | 별도의 8비트·16비트 접근 2,056건과 한 픽셀 호출 통과 | 실제 C 호출자의 관찰값 |
| 처리 시간 | 4K 프레임당 1회 호출, 32쌍 측정 | 이 노트북의 Windows x64 실행 |

최종 바이트를 다시 읽어 분기 목적지, 메모리 피연산자와 반복의 앞뒤 경계를 대조한다. 명시적인 스택 사용, 스필, 힙 할당, 호출은 모두 0이다. `ret` 자체가 소비하는 반환 주소는 명시적 스택 예산에서 제외한다. 정적 명령 수는 반복 횟수를 곱하지 않는다. 다른 함수에서 호출하는 비용이나 CPU 사이클까지 보장하지 않는다.

내보내기에는 엄격 검사가 항상 적용된다. 세 명령 모두 동일한 오브젝트를 만들고 검사한 뒤에만 새 파일을 쓴다. 계약을 입증하지 못하면 출력을 거부한다. 예를 들어 27바이트 함수를 26바이트로 제한하면 `S324`와 함께 위반한 필드, 실제 길이, 상한, 기계어 위치와 바이트가 나온다. `//%gy1` 표가 있으면 상위 언어의 원래 UTF-8 바이트 범위도 돌려준다.

검사용 컴파일러에서 출력 직전의 기계어를 바꾸어 호출, 스택 저장, 틀린 조건, 분기 변위, 메모리 피연산자, 셔플 즉시값, 역방향 분기, 반환 명령 오류를 넣었다. 8종을 모두 거부했다. 심볼 크기 오류 1종과 ELF 배치 오류 4종도 거부했다. SIMD 초기화만 남거나 16바이트 이상 처리하는 루프의 일부 저장에 벡터 계산 경로가 사라져도 `require_simd`를 만족하지 못한다. 이 검증 범위는 지원하는 명령 집합으로 한정한다.

## 같은 구조, 다른 계산

```text
@machine_contract {
    target: x86_64
    range0: 0 255
    range1: 0 255
    range2: 128 128
    max_bytes: 27
    max_stack: 0
    max_branches: 0
    allow_calls: false
    allow_spill: false
    allow_heap: false
    require_simd: true
}
fn premul(rgba:[i64;8], scale:[i64;8], bias:[i64;8])->[i64;8] {
    asm u16x8 {
        pmullw xmm0, xmm1
        paddw xmm0, xmm2
        movdqa xmm4, xmm0
        psrlw xmm4, 8
        paddw xmm0, xmm4
        psrlw xmm0, 8
        ret
    }
}
```

이 함수와 아래의 연산식은 각 레인에서 같은 값을 계산했다.

```text
@machine_contract {
    target: x86_64
    range0: 0 255
    range1: 0 255
    range2: 128 128
    max_bytes: 39
    max_stack: 0
    max_branches: 0
    allow_calls: false
    allow_spill: false
    allow_heap: false
    require_simd: true
}
fn premul_expr(rgba:[i64;8], scale:[i64;8], bias:[i64;8])->[i64;8] {
    kernel u16x8 {
        return shr_words(add_wrap(
             add_wrap(mul_lo(rgba,scale),bias),
             shr_words(add_wrap(mul_lo(rgba,scale),bias),8)
        ),8);
    }
}
```

| 구현 | 코드 크기 | 명령 수 | 색상·알파 조합 오답 |
|---|---:|---:|---:|
| 직접 지정한 명령 | 27 B | 7 | 0 |
| 위 함수의 첫 `psrlw xmm4, 8`만 9로 변경 | 27 B | 7 | 7,812 |
| 연산식 | 39 B | 10 | 0 |

고의 오류 버전도 구조 검사를 통과한다. 색상 149와 알파 6에서 기준값 4 대신 3을 낸다. 계산 대조는 아래 절차로 재현한다. `scale`의 각 레인을 알파값으로 채우고 편향은 128로 둔다. 검증 결과 파일은 계산의 정확성과 처리 속도를 자동 인증하지 않는다.

```cpp
unsigned errors = 0;
for (unsigned c = 0; c < 256; ++c)
    for (unsigned a = 0; a < 256; ++a) {
        __m128i y = premul_bad(_mm_set1_epi16(c), _mm_set1_epi16(a),
                               _mm_set1_epi16(128));
        errors += (unsigned)_mm_extract_epi16(y, 0) != (c*a+127)/255;
    }
```

`range0` 등의 경계는 양끝을 포함한다. 생성된 헤더의 `gyeol_valid_premul`로 확인하거나 헤더를 포함하기 전에 `GYEOL_DEBUG`를 정의한다. 디버그 래퍼가 300을 거부하고 중단하는 것을 확인했다. 헤더를 거치지 않는 직접 호출에서는 입력 전제의 책임이 호출자에게 있다.

## 측정과 한계

Windows에서 Clang 19.1.7과 SSE2, `-O3 -mno-avx`를 사용했다. 양쪽에 같은 3840×2160 RGBA8 버퍼를 넘기고, 매회 원본 복구와 전 바이트 대조는 시간 측정에서 제외했다. 각 구현을 네 번 예열한 뒤 순서를 무작위로 섞은 32쌍에서 각각 16회씩 먼저 실행했다.

최종 컴파일러의 중앙값은 결 **4.8287 ms**, C++ 인트린식 **4.88295 ms**다. 두 중앙값의 비율은 **98.89%**다. 쌍별 비율의 중앙값은 98.39%다. 입력 바이트 기준 처리량은 약 6.87 GB/s다. 검증 프로그램의 최대 작업 집합은 104,796,160바이트이며, 원본·작업·기준 버퍼와 실행 이미지가 포함된다. 같은 커널의 앞선 세 번의 측정에서 중앙값 비율은 98.68%, 101.11%, 98.54%였다. 이 자료만으로 일반적인 성능 우위를 주장할 수 없다.

Windows 시험에는 오브젝트의 함수 바이트 그대로를 COFF에 감싸는 시험용 어댑터와 System V 호출 속성을 사용했다. Linux용 실행 파일은 원본 ELF 오브젝트를 직접 링크하고 최종 함수 바이트까지 확인했다. Linux에서 이 버전의 실행과 성능은 확인하지 않았다.

## 재현

Windows 배포본의 `native` 또는 작업본 루트에서 실행한다. 모든 출력은 새 이름이어야 한다.

```powershell
.\build\gyeol.exe object examples\premultiply_rgba8.gy -o build\rgba8.o
.\build\gyeol.exe header examples\premultiply_rgba8.gy -o build\rgba8.h
.\build\gyeol.exe proof examples\premultiply_rgba8.gy -o build\rgba8.json
.\build\gyeol.exe rebuild -o build\next.exe
.\build\next.exe rebuild -o build\third.exe
Get-FileHash -LiteralPath build\gyeol.exe,build\next.exe,build\third.exe
```

연동 검사 도구는 정상 함수와 오류 함수를 같은 소스에서 만들고 C 및 C++ 호출자를 빌드한다. Windows에서는 검증용 Zig 경로가 필요하다. Linux에서는 설치되어 있는 `cc`와 `c++`을 사용할 수 있다. Python 스크립트는 검증을 진행한다.

```powershell
python -I -B -S tests\exports.py
python -I -B -S tests\link_kernels.py --zig build\validation\zig-x86_64-windows-0.14.1\zig.exe --out build\validation\fresh
```

## 판단 기준과 다음 단계

기존 기술 중 [Jasmin](https://jasmin-lang.readthedocs.io/en/latest/)은 검증 가능한 저레벨 프로그래밍, [ISPC](https://ispc.github.io/)는 SPMD 기반 SIMD, [Halide](https://halide-lang.org/)는 연산과 실행 일정의 분리, [Highway](https://github.com/google/highway)는 여러 CPU에서의 이식성에 강점이 있다. 결의 가설은 연산식, 최종 기계어 조건, 소스 위치 진단의 조합이 작성과 검증의 부담을 줄인다는 것이다. 이 구현에는 형식 검증된 전체 컴파일러나 AI 생산성 우위에 대한 증거가 없다.

- Preview 17은 한 개의 제자리 이미지 커널과 전체 함수 검사를 묶는다. 지원하는 조건에서 실제 오답, 범위 침범, 계약 오인 통과가 발생하면 출시를 멈춘다. 고의 오류 대조군은 계산 검사가 작동하는지 확인하기 위해 보존한다.
- Preview 18은 독립적인 두 번째 과제와 공통 부분식 제거, 레지스터 할당 개선을 검증한다. 현재 연산식의 39바이트를 27바이트로 제한하면 컴파일이 거부된다. 두 번째 과제까지 전용 패턴이 필요하면 기능 확장을 멈추고 백엔드를 재검토한다.
- Preview 19에서 다중 버퍼와 복합 루프, AVX2 여부를 검토한다. Preview 20은 보류한다.
- 같은 ISA의 C++ 처리 시간 대비 115% 이내라는 기준과 세부 단계별 32,768토큰 재검토 간격은 잠정안이다. 실측 API 사용량 영수증은 수집하지 않았다. 토큰 절감과 범용 언어 확장은 이번 개발의 목표에서 제외한다.
