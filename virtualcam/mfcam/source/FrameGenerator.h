#pragma once

// Deep-Live-Cam: frames come from the app through a memory-mapped file,
// %ProgramData%\DeepLiveCam\camera-frame.bin, written by
// modules/virtual_camera.py (_MediaFoundationBackend). A file (instead of a
// named section) works across the user's session and the Frame Server
// service in session 0 without SeCreateGlobalPrivilege.
//
// Layout (little-endian):
//   0  uint32 magic 'DLCV' (0x56434C44)    4  uint32 version (1)
//   8  uint32 width                        12 uint32 height
//   16 uint32 active slot (0 or 1)         20 uint32 reserved
//   24 uint64 frame number                 32 uint64 write time, Unix ms
//   64 slot 0: width*height*4 BGRA, top-down
//   64 + width*height*4: slot 1
// The writer fills the inactive slot, then publishes it via "active slot".
#define DLC_FRAME_MAGIC 0x56434C44
#define DLC_FRAME_VERSION 1
#define DLC_FRAME_HEADER_SIZE 64
#define DLC_FRAME_STALE_MS 1500

class SharedFrameReader
{
	HANDLE _file;
	HANDLE _mapping;
	const BYTE* _view;
	ULONGLONG _size;
	ULONGLONG _lastOpenAttempt;

	void Close();
	bool Open();

public:
	SharedFrameReader() : _file(INVALID_HANDLE_VALUE), _mapping(nullptr), _view(nullptr), _size(0), _lastOpenAttempt(0) {}
	~SharedFrameReader() { Close(); }

	// Copies the latest frame into `dest` (top-down BGRA, `destStride` bytes
	// per row) when one of exactly width x height is fresh. Returns false when
	// the app is not sending, so the caller can show a placeholder.
	bool TryRead(BYTE* dest, LONG destStride, UINT width, UINT height);
};

class FrameGenerator
{
	UINT _width;
	UINT _height;
	ULONGLONG _frame;
	MFTIME _prevTime;
	UINT _fps;
	HANDLE _deviceHandle;
	SharedFrameReader _shared;
	std::vector<BYTE> _frameBuffer;
	bool _placeholderDrawn;
	wil::com_ptr_nothrow<ID3D11Texture2D> _texture;
	wil::com_ptr_nothrow<ID2D1RenderTarget> _renderTarget;
	wil::com_ptr_nothrow<ID2D1SolidColorBrush> _whiteBrush;
	wil::com_ptr_nothrow<IDWriteTextFormat> _textFormat;
	wil::com_ptr_nothrow<IDWriteFactory> _dwrite;
	wil::com_ptr_nothrow<IMFTransform> _converter;
	wil::com_ptr_nothrow<IWICBitmap> _bitmap;
	wil::com_ptr_nothrow<IMFDXGIDeviceManager> _dxgiManager;

	HRESULT CreateRenderTargetResources(UINT width, UINT height);
	HRESULT DrawPlaceholder();

public:
	FrameGenerator() :
		_width(0),
		_height(0),
		_frame(0),
		_fps(0),
		_deviceHandle(nullptr),
		_placeholderDrawn(false),
		_prevTime(MFGetSystemTime())
	{

	}

	~FrameGenerator()
	{
		if (_dxgiManager && _deviceHandle)
		{
			auto hr = _dxgiManager->CloseDeviceHandle(_deviceHandle); // don't report error at that point
			if (FAILED(hr))
			{
				WINTRACE(L"FrameGenerator CloseDeviceHandle: 0x%08X", hr);
			}
		}
	}

	HRESULT SetD3DManager(IUnknown* manager, UINT width, UINT height);
	const bool HasD3DManager() const;
	HRESULT EnsureRenderTarget(UINT width, UINT height);
	HRESULT Generate(IMFSample* sample, REFGUID format, IMFSample** outSample);
};
