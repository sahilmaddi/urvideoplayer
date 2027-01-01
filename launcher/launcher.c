#define UNICODE
#include <windows.h>
#include <shellapi.h>
#include <wchar.h>
/* Starts the bundled Python with the app folder's own libraries on PATH. */
int WINAPI wWinMain(HINSTANCE a, HINSTANCE b, LPWSTR args, int show) {
  static WCHAR dir[32768], path[65536], old[32768], cmd[32767];
  GetModuleFileNameW(NULL, dir, 32768); *wcsrchr(dir, L'\\') = 0;
  GetEnvironmentVariableW(L"PATH", old, 32768);
  swprintf(path, 65536, L"%ls\\engine;%ls\\runtime;%ls\\runtime\\Library\\bin;%ls\\runtime\\Scripts;%ls", dir, dir, dir, dir, old);
  SetEnvironmentVariableW(L"PATH", path);
  SetEnvironmentVariableW(L"PYTHONHOME", NULL); SetEnvironmentVariableW(L"PYTHONPATH", NULL);
  SetEnvironmentVariableW(L"PYTHONNOUSERSITE", L"1");
  swprintf(cmd, 32767, L"\"%ls\\runtime\\pythonw.exe\" \"%ls\\app\\main.py\" %ls", dir, dir, args);
  STARTUPINFOW si = { sizeof si }; PROCESS_INFORMATION pi;
  if (!CreateProcessW(NULL, cmd, NULL, NULL, FALSE, 0, NULL, NULL, &si, &pi)) {
    MessageBoxW(NULL, L"URVideoPlayer could not start. Keep URVideoPlayer.exe in the same folder as app, engine and runtime.", L"URVideoPlayer", MB_ICONERROR);
    return 1;
  }
  AllowSetForegroundWindow(pi.dwProcessId);
  return 0;
}
