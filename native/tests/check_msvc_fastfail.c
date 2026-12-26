/* Observe only this test's own children. A process exit code alone cannot
   distinguish an invalid argument from the other __fastfail reasons. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <wchar.h>
#if !defined(_MSC_VER) || defined(__clang__) || !defined(_M_X64) || !defined(GYEOL_DEBUG)
#error This test requires MSVC x64 with GYEOL_DEBUG
#endif
#include "msvc_fastfail.h"

static int failed(const char *operation) {
    fprintf(stderr, "%s failed (%lu)\n", operation, GetLastError());
    return 1;
}

static int observe(const wchar_t *test) {
    wchar_t path[32768], command[128];
    STARTUPINFOW startup = {0};
    PROCESS_INFORMATION child;
    DEBUG_EVENT event;
    DWORD exception = 0, exit_code = 0;
    ULONG_PTR reason = 0;
    DWORD length = GetModuleFileNameW(NULL, path, ARRAYSIZE(path));
    if (!length || length >= ARRAYSIZE(path)) return 1;
    if (swprintf_s(command, ARRAYSIZE(command), L"probe child %ls", test) < 0) return 2;
    startup.cb = sizeof startup;
    if (!CreateProcessW(path, command, NULL, NULL, FALSE, DEBUG_ONLY_THIS_PROCESS,
                        NULL, NULL, &startup, &child)) return failed("CreateProcessW");
    CloseHandle(child.hThread);
    CloseHandle(child.hProcess);
    do {
        DWORD action = DBG_CONTINUE;
        if (!WaitForDebugEvent(&event, 30000)) return failed("WaitForDebugEvent");
        switch (event.dwDebugEventCode) {
        case CREATE_PROCESS_DEBUG_EVENT:
            if (event.u.CreateProcessInfo.hFile) CloseHandle(event.u.CreateProcessInfo.hFile);
            break;
        case LOAD_DLL_DEBUG_EVENT:
            if (event.u.LoadDll.hFile) CloseHandle(event.u.LoadDll.hFile);
            break;
        case EXCEPTION_DEBUG_EVENT: {
            const EXCEPTION_DEBUG_INFO *info = &event.u.Exception;
            const EXCEPTION_RECORD *record = &info->ExceptionRecord;
            if (info->dwFirstChance && record->ExceptionCode == EXCEPTION_BREAKPOINT) break;
            /* Pass the exception back to Windows and observe the real exit. */
            action = DBG_EXCEPTION_NOT_HANDLED;
            if (!info->dwFirstChance && (record->ExceptionFlags & EXCEPTION_NONCONTINUABLE)) {
                exception = record->ExceptionCode;
                if (record->NumberParameters) reason = record->ExceptionInformation[0];
            }
            break;
        }
        case EXIT_PROCESS_DEBUG_EVENT:
            exit_code = event.u.ExitProcess.dwExitCode;
            break;
        }
        if (!ContinueDebugEvent(event.dwProcessId, event.dwThreadId, action))
            return failed("ContinueDebugEvent");
    } while (event.dwDebugEventCode != EXIT_PROCESS_DEBUG_EVENT);
    printf("{\"exception\":\"0x%08lX\",\"reason\":%llu,\"exit\":\"0x%08lX\"}\n",
           exception, (unsigned long long)reason, exit_code);
    return 0;
}

int wmain(int argc, wchar_t **argv) {
    const __m128i data = _mm_setr_epi16(0, 1, 2, 127, 128, 149, 254, 255);
    const __m128i scale = _mm_set1_epi16(6);
    const __m128i bias = _mm_set1_epi16(128);
    if (argc == 1) {
        uint16_t lanes[8];
        _mm_storeu_si128((__m128i *)(void *)lanes, premul(data, scale, bias));
        printf("{\"scalar\":[%lld,%lld,%lld],\"lanes\":[",
               affine(0, 0, 0), affine(12, 3, 5), affine(31, 31, 63));
        for (int i = 0; i < 8; ++i) printf("%s%d", i ? "," : "", lanes[i]);
        puts("]}");
        return 0;
    }
    if (argc == 2) return observe(argv[1]);
    if (argc < 3 || wcscmp(argv[1], L"child")) return 6;
    /* Runtime inputs keep the generated range checks live under /O2. */
    if (argc == 6 && !wcscmp(argv[2], L"affine")) {
        affine(wcstoll(argv[3], NULL, 10), wcstoll(argv[4], NULL, 10), wcstoll(argv[5], NULL, 10));
    } else if (argc == 4 && !wcscmp(argv[2], L"premul")) {
        int sample = (int)wcstol(argv[3], NULL, 10);
        premul(_mm_insert_epi16(data, sample, 7), scale, bias);
    } else return 7;
    return 0;
}
