#include "pch.h"
#include "Undocumented.h"
#include "Tools.h"
#include "EnumNames.h"
#include "MFTools.h"
#include "FrameGenerator.h"

static ULONGLONG UnixTimeMs()
{
	FILETIME ft;
	GetSystemTimeAsFileTime(&ft);
	ULARGE_INTEGER value;
	value.LowPart = ft.dwLowDateTime;
	value.HighPart = ft.dwHighDateTime;
	return (value.QuadPart - 116444736000000000ULL) / 10000; // 100ns since 1601 -> ms since 1970
}

void SharedFrameReader::Close()
{
	if (_view)
	{
		UnmapViewOfFile(_view);
		_view = nullptr;
	}
	if (_mapping)
	{
		CloseHandle(_mapping);
		_mapping = nullptr;
	}
	if (_file != INVALID_HANDLE_VALUE)
	{
		CloseHandle(_file);
		_file = INVALID_HANDLE_VALUE;
	}
	_size = 0;
}

bool SharedFrameReader::Open()
{
	if (_view)
		return true;

	// The app may not have created the file yet; retry at most once a second.
	auto now = GetTickCount64();
	if (_lastOpenAttempt && now - _lastOpenAttempt < 1000)
		return false;
	_lastOpenAttempt = now;

	wil::unique_cotaskmem_string programData;
	if (FAILED(SHGetKnownFolderPath(FOLDERID_ProgramData, 0, nullptr, &programData)))
		return false;

	auto path = std::wstring(programData.get()) + L"\\DeepLiveCam\\camera-frame.bin";
	_file = CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
	if (_file == INVALID_HANDLE_VALUE)
		return false;

	LARGE_INTEGER size{};
	if (!GetFileSizeEx(_file, &size) || size.QuadPart < DLC_FRAME_HEADER_SIZE)
	{
		Close();
		return false;
	}

	_mapping = CreateFileMappingW(_file, nullptr, PAGE_READONLY, 0, 0, nullptr);
	if (!_mapping)
	{
		Close();
		return false;
	}

	_view = (const BYTE*)MapViewOfFile(_mapping, FILE_MAP_READ, 0, 0, 0);
	if (!_view)
	{
		Close();
		return false;
	}

	_size = (ULONGLONG)size.QuadPart;
	WINTRACE(L"SharedFrameReader opened '%s' size:%I64u", path.c_str(), _size);
	return true;
}

bool SharedFrameReader::TryRead(BYTE* dest, LONG destStride, UINT width, UINT height)
{
	if (!Open())
		return false;

	auto header = _view;
	auto magic = *(const volatile UINT32*)(header + 0);
	auto version = *(const volatile UINT32*)(header + 4);
	auto frameWidth = *(const volatile UINT32*)(header + 8);
	auto frameHeight = *(const volatile UINT32*)(header + 12);
	auto slot = *(const volatile UINT32*)(header + 16);
	auto writeTime = *(const volatile UINT64*)(header + 32);
	if (magic != DLC_FRAME_MAGIC || version != DLC_FRAME_VERSION || slot > 1)
		return false;
	if (frameWidth != width || frameHeight != height)
		return false;

	auto frameBytes = (ULONGLONG)width * height * 4;
	if (DLC_FRAME_HEADER_SIZE + 2 * frameBytes > _size)
	{
		// the writer grew the file since we mapped it: remap on the next frame
		Close();
		_lastOpenAttempt = 0;
		return false;
	}

	auto now = UnixTimeMs();
	if (writeTime + DLC_FRAME_STALE_MS < now || writeTime > now + 5000)
		return false; // app stopped sending (or clock nonsense): show the placeholder

	auto source = header + DLC_FRAME_HEADER_SIZE + slot * frameBytes;
	auto rowBytes = width * 4;
	if (destStride == (LONG)rowBytes)
	{
		CopyMemory(dest, source, (SIZE_T)frameBytes);
	}
	else
	{
		for (UINT y = 0; y < height; y++)
		{
			CopyMemory(dest + (LONG_PTR)y * destStride, source + (SIZE_T)y * rowBytes, rowBytes);
		}
	}
	return true;
}

HRESULT FrameGenerator::EnsureRenderTarget(UINT width, UINT height)
{
	_placeholderDrawn = false;
	if (!HasD3DManager())
	{
		// create a D2D1 render target from WIC bitmap
		wil::com_ptr_nothrow<ID2D1Factory> d2d1Factory;
		RETURN_IF_FAILED(D2D1CreateFactory(D2D1_FACTORY_TYPE_MULTI_THREADED, IID_PPV_ARGS(&d2d1Factory)));

		wil::com_ptr_nothrow<IWICImagingFactory> wicFactory;
		RETURN_IF_FAILED(CoCreateInstance(CLSID_WICImagingFactory, nullptr, CLSCTX_ALL, IID_PPV_ARGS(&wicFactory)));

		RETURN_IF_FAILED(wicFactory->CreateBitmap(width, height, GUID_WICPixelFormat32bppPBGRA, WICBitmapCacheOnDemand, &_bitmap));

		D2D1_RENDER_TARGET_PROPERTIES props{};
		props.pixelFormat.format = DXGI_FORMAT_B8G8R8A8_UNORM;
		props.pixelFormat.alphaMode = D2D1_ALPHA_MODE_PREMULTIPLIED;
		RETURN_IF_FAILED(d2d1Factory->CreateWicBitmapRenderTarget(_bitmap.get(), props, &_renderTarget));

		RETURN_IF_FAILED(CreateRenderTargetResources(width, height));
	}

	_prevTime = MFGetSystemTime();
	_frame = 0;
	return S_OK;
}

const bool FrameGenerator::HasD3DManager() const
{
	return _texture != nullptr;
}

HRESULT FrameGenerator::SetD3DManager(IUnknown* manager, UINT width, UINT height)
{
	RETURN_HR_IF_NULL(E_POINTER, manager);
	RETURN_HR_IF(E_INVALIDARG, !width || !height);

	RETURN_IF_FAILED(manager->QueryInterface(&_dxgiManager));
	RETURN_IF_FAILED(_dxgiManager->OpenDeviceHandle(&_deviceHandle));

	wil::com_ptr_nothrow<ID3D11Device> device;
	RETURN_IF_FAILED(_dxgiManager->GetVideoService(_deviceHandle, IID_PPV_ARGS(&device)));

	// create a texture/surface to write
	CD3D11_TEXTURE2D_DESC desc
	(
		DXGI_FORMAT_B8G8R8A8_UNORM,
		width,
		height,
		1,
		1,
		D3D11_BIND_SHADER_RESOURCE | D3D11_BIND_RENDER_TARGET
	);
	RETURN_IF_FAILED(device->CreateTexture2D(&desc, nullptr, &_texture));
	wil::com_ptr_nothrow<IDXGISurface> surface;
	RETURN_IF_FAILED(_texture.copy_to(&surface));

	// create a D2D1 render target from 2D GPU surface
	wil::com_ptr_nothrow<ID2D1Factory> d2d1Factory;
	RETURN_IF_FAILED(D2D1CreateFactory(D2D1_FACTORY_TYPE_MULTI_THREADED, IID_PPV_ARGS(&d2d1Factory)));

	auto props = D2D1::RenderTargetProperties
	(
		D2D1_RENDER_TARGET_TYPE_DEFAULT,
		D2D1::PixelFormat(DXGI_FORMAT_UNKNOWN, D2D1_ALPHA_MODE_PREMULTIPLIED)
	);
	RETURN_IF_FAILED(d2d1Factory->CreateDxgiSurfaceRenderTarget(surface.get(), props, &_renderTarget));

	RETURN_IF_FAILED(CreateRenderTargetResources(width, height));

	// create GPU RGB => NV12 converter
	RETURN_IF_FAILED(CoCreateInstance(CLSID_VideoProcessorMFT, nullptr, CLSCTX_ALL, IID_PPV_ARGS(&_converter)));

	wil::com_ptr_nothrow<IMFAttributes> atts;
	RETURN_IF_FAILED(_converter->GetAttributes(&atts));
	TraceMFAttributes(atts.get(), L"VideoProcessorMFT");

	MFT_OUTPUT_STREAM_INFO info{};
	RETURN_IF_FAILED(_converter->GetOutputStreamInfo(0, &info));
	WINTRACE(L"FrameGenerator::SetD3DManager CLSID_VideoProcessorMFT flags:0x%08X size:%u alignment:%u", info.dwFlags, info.cbSize, info.cbAlignment);

	wil::com_ptr_nothrow<IMFMediaType> inputType;
	RETURN_IF_FAILED(MFCreateMediaType(&inputType));
	inputType->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
	inputType->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_RGB32);
	MFSetAttributeSize(inputType.get(), MF_MT_FRAME_SIZE, width, height);
	RETURN_IF_FAILED(_converter->SetInputType(0, inputType.get(), 0));

	wil::com_ptr_nothrow<IMFMediaType> outputType;
	RETURN_IF_FAILED(MFCreateMediaType(&outputType));
	outputType->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
	outputType->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_NV12);
	MFSetAttributeSize(outputType.get(), MF_MT_FRAME_SIZE, width, height);
	RETURN_IF_FAILED(_converter->SetOutputType(0, outputType.get(), 0));

	// make sure the video processor works on GPU
	RETURN_IF_FAILED(_converter->ProcessMessage(MFT_MESSAGE_SET_D3D_MANAGER, (ULONG_PTR)manager));
	return S_OK;
}

// common to CPU & GPU
HRESULT FrameGenerator::CreateRenderTargetResources(UINT width, UINT height)
{
	assert(_renderTarget);
	RETURN_IF_FAILED(_renderTarget->CreateSolidColorBrush(D2D1::ColorF(1, 1, 1, 1), &_whiteBrush));

	RETURN_IF_FAILED(DWriteCreateFactory(DWRITE_FACTORY_TYPE_SHARED, __uuidof(IDWriteFactory), (IUnknown**)&_dwrite));
	RETURN_IF_FAILED(_dwrite->CreateTextFormat(L"Segoe UI", nullptr, DWRITE_FONT_WEIGHT_NORMAL, DWRITE_FONT_STYLE_NORMAL, DWRITE_FONT_STRETCH_NORMAL, 40, L"", &_textFormat));
	RETURN_IF_FAILED(_textFormat->SetParagraphAlignment(DWRITE_PARAGRAPH_ALIGNMENT_CENTER));
	RETURN_IF_FAILED(_textFormat->SetTextAlignment(DWRITE_TEXT_ALIGNMENT_CENTER));
	_width = width;
	_height = height;
	return S_OK;
}

// Deep-Live-Cam: shown while the app is not sending frames.
HRESULT FrameGenerator::DrawPlaceholder()
{
	RETURN_HR_IF_NULL(E_UNEXPECTED, _renderTarget.get());
	RETURN_HR_IF_NULL(E_UNEXPECTED, _textFormat.get());

	_renderTarget->BeginDraw();
	_renderTarget->Clear(D2D1::ColorF(0.08f, 0.08f, 0.1f, 1));
	const wchar_t text[] = L"Deep-Live-Cam Camera\nStart Live in Deep-Live-Cam to send video";
	wil::com_ptr_nothrow<IDWriteTextLayout> layout;
	RETURN_IF_FAILED(_dwrite->CreateTextLayout(text, (UINT32)wcslen(text), _textFormat.get(), (FLOAT)_width, (FLOAT)_height, &layout));
	_renderTarget->DrawTextLayout(D2D1::Point2F(0, 0), layout.get(), _whiteBrush.get());
	RETURN_IF_FAILED(_renderTarget->EndDraw());
	return S_OK;
}

// Deep-Live-Cam: CPU path only (see MediaStream::SetD3DManager). Each sample is
// the app's latest frame from shared memory, or the placeholder image.
HRESULT FrameGenerator::Generate(IMFSample* sample, REFGUID format, IMFSample** outSample)
{
	RETURN_HR_IF_NULL(E_POINTER, sample);
	RETURN_HR_IF_NULL(E_POINTER, outSample);
	*outSample = nullptr;
	RETURN_HR_IF(E_UNEXPECTED, HasD3DManager());
	RETURN_HR_IF_NULL(E_UNEXPECTED, _bitmap.get());

	const UINT stride = _width * 4;
	_frameBuffer.resize((size_t)stride * _height);

	if (_shared.TryRead(_frameBuffer.data(), stride, _width, _height))
	{
		_placeholderDrawn = false;
	}
	else
	{
		if (!_placeholderDrawn)
		{
			RETURN_IF_FAILED(DrawPlaceholder());
			_placeholderDrawn = true;
		}
		WICRect rect{ 0, 0, (INT)_width, (INT)_height };
		RETURN_IF_FAILED(_bitmap->CopyPixels(&rect, stride, (UINT)_frameBuffer.size(), _frameBuffer.data()));
	}

	wil::com_ptr_nothrow<IMFMediaBuffer> mediaBuffer;
	RETURN_IF_FAILED(sample->GetBufferByIndex(0, &mediaBuffer));
	wil::com_ptr_nothrow<IMF2DBuffer2> buffer2D;
	RETURN_IF_FAILED(mediaBuffer->QueryInterface(IID_PPV_ARGS(&buffer2D)));

	BYTE* scanline;
	LONG pitch;
	BYTE* start;
	DWORD length;
	RETURN_IF_FAILED(buffer2D->Lock2DSize(MF2DBuffer_LockFlags_Write, &scanline, &pitch, &start, &length));

	HRESULT hr = S_OK;
	if (format == MFVideoFormat_NV12)
	{
		hr = RGB32ToNV12(_frameBuffer.data(), (ULONG)_frameBuffer.size(), stride, _width, _height, scanline, length, pitch);
	}
	else
	{
		for (UINT y = 0; y < _height; y++)
		{
			CopyMemory(scanline + (LONG_PTR)y * pitch, _frameBuffer.data() + (size_t)y * stride, stride);
		}
	}
	buffer2D->Unlock2D();
	RETURN_IF_FAILED(hr);

	_frame++;
	sample->AddRef();
	*outSample = sample;
	return S_OK;
}
