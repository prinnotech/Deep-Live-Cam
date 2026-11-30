// Creates or removes the "Deep-Live-Cam Camera" Windows 11 virtual camera.
//
//   dlc_camera_setup.exe install   (admin) create it for all users; it stays
//                                  until removed, across reboots
//   dlc_camera_setup.exe remove    (admin) remove it
//
// The camera's media source (DlcCameraSource.dll, CLSID below) must already
// be registered with regsvr32 from a folder the Frame Server can read.
#include <windows.h>
#include <mfapi.h>
#include <mfvirtualcamera.h>
#include <cstdio>
#include <cwchar>

#pragma comment(lib, "mfplat")
#pragma comment(lib, "mfsensorgroup")
#pragma comment(lib, "ole32")

static const wchar_t CAMERA_NAME[] = L"Deep-Live-Cam Camera";
// Must match CLSID_VCam in ../source/dllmain.cpp.
static const wchar_t SOURCE_CLSID[] = L"{83c14f95-20b4-4fe9-8929-3b0a7632b294}";

static HRESULT CreateCamera(IMFVirtualCamera** camera)
{
	return MFCreateVirtualCamera(
		MFVirtualCameraType_SoftwareCameraSource,
		MFVirtualCameraLifetime_System,
		MFVirtualCameraAccess_AllUsers,
		CAMERA_NAME,
		SOURCE_CLSID,
		nullptr,
		0,
		camera);
}

int wmain(int argc, wchar_t** argv)
{
	if (argc != 2 || (wcscmp(argv[1], L"install") != 0 && wcscmp(argv[1], L"remove") != 0))
	{
		fwprintf(stderr, L"usage: dlc_camera_setup.exe install|remove\n");
		return 2;
	}
	const bool install = wcscmp(argv[1], L"install") == 0;

	HRESULT hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
	if (SUCCEEDED(hr))
		hr = MFStartup(MF_VERSION);

	IMFVirtualCamera* camera = nullptr;
	if (SUCCEEDED(hr))
		hr = CreateCamera(&camera);
	if (SUCCEEDED(hr))
		hr = install ? camera->Start(nullptr) : camera->Remove();

	if (camera)
	{
		if (install)
			camera->Shutdown(); // releases this process's handle; a System-lifetime camera stays
		camera->Release();
	}
	MFShutdown();
	CoUninitialize();

	if (FAILED(hr))
	{
		wchar_t message[512] = L"";
		FormatMessageW(FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS, nullptr, hr, 0, message, 512, nullptr);
		fwprintf(stderr, L"%s failed: 0x%08X %s\n", install ? L"install" : L"remove", (unsigned)hr, message);
		if (hr == E_ACCESSDENIED)
			fwprintf(stderr, L"Run as administrator, and register DlcCameraSource.dll from a folder all users can read (e.g. C:\\ProgramData).\n");
		return 1;
	}
	wprintf(L"%s: %s\n", CAMERA_NAME, install ? L"installed" : L"removed");
	return 0;
}
