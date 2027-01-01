#include "TirSpout.h"

#include "ClearQuad.h"
#include "DynamicRHI.h"
#include "Engine/Engine.h"
#include "Engine/GameViewportClient.h"
#include "Engine/TextureRenderTarget2D.h"
#include "Framework/Application/SlateApplication.h"
#include "ID3D12DynamicRHI.h"
#include "RHICommandList.h"
#include "RHIGPUReadback.h"
#include "RHIStaticStates.h"
#include "Rendering/SlateRenderer.h"
#include "RenderingThread.h"
#include "Slate/SlateViewportProvider.h"
#include "TextureResource.h"
#include "UObject/StrongObjectPtr.h"
#include "Widgets/SWindow.h"

#include "Windows/AllowWindowsPlatformTypes.h"
#include <d3d11.h>
#include <dxgi1_4.h>
#include <wrl/client.h>
#include <atomic>
#include "Windows/HideWindowsPlatformTypes.h"

DEFINE_LOG_CATEGORY_STATIC(LogTirSpout, Log, All);

namespace
{
using Microsoft::WRL::ComPtr;

constexpr const ANSICHAR* Sender = "TaiwanInfiniteRide";
constexpr int32 NameSize = 256;
constexpr int32 MaxSenders = 64;

/** Spout 規定的共用記憶體內容，欄位順序不可更動。 */
struct FSenderInfo
{
	uint32 Handle;
	uint32 Width;
	uint32 Height;
	uint32 Format;
	uint32 Usage;
	uint8 Description[256];
	uint32 Partner;
};
static_assert(sizeof(FSenderInfo) == 280);

/** 有名稱的共用記憶體，存取時以 Spout 慣用的「名稱_mutex」互斥。 */
struct FShared
{
	HANDLE Map = nullptr;
	HANDLE Lock = nullptr;
	uint8* Data = nullptr;
	SIZE_T Size = 0;

	bool Open(const FAnsiString& Name, uint32 Want)
	{
		Map = CreateFileMappingA(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, Want, *Name);
		Lock = CreateMutexA(nullptr, 0, *(Name + "_mutex"));
		Data = Map ? static_cast<uint8*>(MapViewOfFile(Map, FILE_MAP_ALL_ACCESS, 0, 0, 0)) : nullptr;
		MEMORY_BASIC_INFORMATION Info;
		Size = Data && VirtualQuery(Data, &Info, sizeof(Info)) ? Info.RegionSize : 0;
		return Data && Lock;
	}

	/** 等不到鎖就不改，回傳 false，由呼叫端稍後再試。 */
	bool Edit(TFunctionRef<void()> Change)
	{
		const DWORD Got = WaitForSingleObject(Lock, 100);
		if (Got == WAIT_OBJECT_0 || Got == WAIT_ABANDONED)
		{
			Change();
			ReleaseMutex(Lock);
			return true;
		}
		return false;
	}

	void Close()
	{
		if (Data) { UnmapViewOfFile(Data); }
		if (Lock) { CloseHandle(Lock); }
		if (Map) { CloseHandle(Map); }
		*this = FShared();
	}
};

struct FOutput
{
	HANDLE Owner = nullptr;   // 同時只讓一個遊戲使用這個名稱
	HANDLE Count = nullptr;   // 接收端用來判斷有沒有新畫面
	FShared Names, Active, Info;
	ComPtr<ID3D11Device> Device;
	ComPtr<ID3D11Texture2D> Texture;
	FTextureRHIRef Target;
	FTextureRHIRef Ready;  // 先在這裡補成不透明，再一次複製出去。接收端隨時會讀 Target，不能看到半成品
	FIntPoint Size = FIntPoint::ZeroValue;
	double Retry = 0;
};
TUniquePtr<FOutput> Spout;
std::atomic<const SWindow*> Sending = nullptr;  // 沒有指定之前什麼都不送

/** 接收端。前半只在遊戲執行緒使用，後半只在繪圖執行緒使用。 */
struct FInput
{
	TStrongObjectPtr<UTextureRenderTarget2D> Picture;
	uint32 Handle = 0;
	double Next = 0;

	FTextureRHIRef Source;
	uint32 Opened = 0;
	TUniquePtr<FRHIGPUTextureReadback> Peek;
	double PeekAt = 0;
	std::atomic<bool> bSeen = false;  // 最近一次看到的畫面不是全空
	std::atomic<bool> bBad = false;   // 打不開，等對方換一張再試
};
TSharedPtr<FInput, ESPMode::ThreadSafe> Input;

/** 讀別人的共用記憶體。只打開已經存在的，不替對方建立。 */
template <class T>
bool Peer(const ANSICHAR* Name, TFunctionRef<T(const uint8*, SIZE_T)> Read, T& Out)
{
	HANDLE Map = OpenFileMappingA(FILE_MAP_READ, 0, Name);
	const uint8* Data = Map ? static_cast<const uint8*>(MapViewOfFile(Map, FILE_MAP_READ, 0, 0, 0)) : nullptr;
	MEMORY_BASIC_INFORMATION Info;
	const bool bOk = Data && VirtualQuery(Data, &Info, sizeof(Info));
	if (bOk) { Out = Read(Data, Info.RegionSize); }
	if (Data) { UnmapViewOfFile(Data); }
	if (Map) { CloseHandle(Map); }
	return bOk;
}

/** 名單裡有這個名稱才讀它的資料，對方當掉後留下的舊資料不算。 */
bool FindSender(const FAnsiString& Name, FSenderInfo& Out)
{
	bool bListed = false;
	Peer<bool>("SpoutSenderNames", [&Name](const uint8* Data, SIZE_T Size)
	{
		for (SIZE_T At = 0; At + NameSize <= Size && Data[At]; At += NameSize)
		{
			if (FCStringAnsi::Strncmp(reinterpret_cast<const ANSICHAR*>(Data + At), *Name, NameSize) == 0) { return true; }
		}
		return false;
	}, bListed);
	Out = {};
	return bListed && Peer<FSenderInfo>(*Name, [](const uint8* Data, SIZE_T Size) { return Size >= sizeof(FSenderInfo) ? *reinterpret_cast<const FSenderInfo*>(Data) : FSenderInfo{}; }, Out) && Out.Handle && Out.Width && Out.Height;
}

/** 複製最新的一張，並每半秒看一次中央是不是全空。手機斷線時 OBS 會送出全透明的畫面。 */
void Receive(FRHICommandListImmediate& Commands, FInput& In, FTextureRenderTargetResource* To, uint32 Handle, FIntPoint Size, EPixelFormat Format)
{
	FRHITexture* Target = To ? To->GetRenderTargetTexture() : nullptr;
	if (In.Opened != Handle)
	{
		In.Opened = Handle;
		In.Source.SafeRelease();
		In.Peek.Reset();
		ComPtr<ID3D12Resource> Shared;
		const bool bOpen = SUCCEEDED(GetID3D12DynamicRHI()->RHIGetDevice(0)->OpenSharedHandle(reinterpret_cast<HANDLE>(UPTRINT(Handle)), IID_PPV_ARGS(&Shared)));
		if (bOpen)
		{
			const D3D12_RESOURCE_DESC Desc = Shared->GetDesc();
			if (int32(Desc.Width) == Size.X && int32(Desc.Height) == Size.Y)
			{
				In.Source = GetID3D12DynamicRHI()->RHICreateTexture2DFromResource(Format, TexCreate_ShaderResource, FClearValueBinding::None, Shared.Get());
			}
		}
		In.bBad = !In.Source;
		UE_LOG(LogTirSpout, Display, TEXT("TIR phone size=%dx%d open=%d"), Size.X, Size.Y, int32(In.Source.IsValid()));
	}
	if (!In.Source || !Target || Target->GetSizeXY() != Size)
	{
		return;
	}
	Commands.Transition({FRHITransitionInfo(In.Source, ERHIAccess::Unknown, ERHIAccess::CopySrc), FRHITransitionInfo(Target, ERHIAccess::Unknown, ERHIAccess::CopyDest)});
	Commands.CopyTexture(In.Source, Target, FRHICopyTextureInfo());
	const double Now = FPlatformTime::Seconds();
	const FIntVector Part(FMath::Min(64, Size.X), FMath::Min(64, Size.Y), 1);
	if (!In.Peek && Now >= In.PeekAt)
	{
		In.PeekAt = Now + 0.5;
		In.Peek = MakeUnique<FRHIGPUTextureReadback>(TEXT("TirPhone"));
		In.Peek->EnqueueCopy(Commands, In.Source, FIntVector((Size.X - Part.X) / 2, (Size.Y - Part.Y) / 2, 0), 0, Part);
	}
	else if (In.Peek && In.Peek->IsReady())
	{
		int32 Pitch = 0;
		if (const uint32* Pixels = static_cast<const uint32*>(In.Peek->Lock(Pitch)))
		{
			bool bSeen = false;
			for (int32 Y = 0; Y < Part.Y && !bSeen; Y += 3)
			{
				for (int32 X = 0; X < Part.X && !bSeen; X += 3)
				{
					const uint32 One = Pixels[Y * Pitch + X];
					bSeen = (One >> 24) != 0 && (One & 0x00F0F0F0) != 0;
				}
			}
			In.bSeen = bSeen;
			In.Peek->Unlock();
		}
		In.Peek.Reset();
	}
	Commands.Transition({FRHITransitionInfo(In.Source, ERHIAccess::CopySrc, ERHIAccess::SRVMask), FRHITransitionInfo(Target, ERHIAccess::CopyDest, ERHIAccess::SRVMask)});
}
FDelegateHandle Ready;

/** 名單以空字串結尾。先移除自己，需要時再加到最後。 */
bool List(bool bAdd)
{
	return Spout->Names.Edit([bAdd]
	{
		ANSICHAR* Names = reinterpret_cast<ANSICHAR*>(Spout->Names.Data);
		const int32 Room = FMath::Min<int32>(MaxSenders, Spout->Names.Size / NameSize);
		TArray<FAnsiString> Keep;
		for (int32 I = 0; I < Room && Names[I * NameSize]; I++)
		{
			if (FCStringAnsi::Strncmp(Names + I * NameSize, Sender, NameSize) != 0)
			{
				Keep.Add(Names + I * NameSize);
			}
		}
		if (bAdd && Keep.Num() < Room)
		{
			Keep.Add(Sender);
		}
		FMemory::Memzero(Names, Room * NameSize);
		for (int32 I = 0; I < Keep.Num(); I++)
		{
			FCStringAnsi::Strncpy(Names + I * NameSize, *Keep[I], NameSize);
		}
	});
}

/** 建立可跨程式讀取的貼圖。OBS 使用 D3D11，所以由 D3D11 建立，再讓遊戲的 D3D12 開啟同一張。 */
bool Resize(FIntPoint Size)
{
	ID3D12DynamicRHI* Rhi = GetID3D12DynamicRHI();
	ID3D12Device* Main = Rhi->RHIGetDevice(0);
	if (!Spout->Device)
	{
		ComPtr<IDXGIFactory4> Factory;
		ComPtr<IDXGIAdapter> Adapter;
		if (FAILED(CreateDXGIFactory1(IID_PPV_ARGS(&Factory))) || FAILED(Factory->EnumAdapterByLuid(Main->GetAdapterLuid(), IID_PPV_ARGS(&Adapter))) ||
			FAILED(D3D11CreateDevice(Adapter.Get(), D3D_DRIVER_TYPE_UNKNOWN, nullptr, D3D11_CREATE_DEVICE_BGRA_SUPPORT, nullptr, 0, D3D11_SDK_VERSION, &Spout->Device, nullptr, nullptr)))
		{
			return false;
		}
	}
	D3D11_TEXTURE2D_DESC Desc = {};
	Desc.Width = Size.X;
	Desc.Height = Size.Y;
	Desc.MipLevels = Desc.ArraySize = Desc.SampleDesc.Count = 1;
	Desc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
	Desc.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
	Desc.MiscFlags = D3D11_RESOURCE_MISC_SHARED;
	ComPtr<ID3D11Texture2D> Texture;
	ComPtr<IDXGIResource> Resource;
	ComPtr<ID3D12Resource> Opened;
	HANDLE Handle = nullptr;
	if (FAILED(Spout->Device->CreateTexture2D(&Desc, nullptr, &Texture)) || FAILED(Texture.As(&Resource)) ||
		FAILED(Resource->GetSharedHandle(&Handle)) || FAILED(Main->OpenSharedHandle(Handle, IID_PPV_ARGS(&Opened))))
	{
		return false;
	}
	const bool bTold = List(true) && Spout->Info.Edit([&]
	{
		FSenderInfo& Info = *reinterpret_cast<FSenderInfo*>(Spout->Info.Data);
		Info = {};
		Info.Handle = uint32(reinterpret_cast<UPTRINT>(Handle));
		Info.Width = Size.X;
		Info.Height = Size.Y;
		Info.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
	});
	if (!bTold)
	{
		return false;  // 接收端還不知道新的一張，舊的先留著
	}
	Spout->Target = Rhi->RHICreateTexture2DFromResource(PF_B8G8R8A8, TexCreate_RenderTargetable | TexCreate_ShaderResource, FClearValueBinding::None, Opened.Get());
	Spout->Ready = RHICreateTexture(FRHITextureCreateDesc::Create2D(TEXT("TirSpoutReady"), Size, PF_B8G8R8A8).SetFlags(TexCreate_RenderTargetable | TexCreate_ShaderResource).SetInitialState(ERHIAccess::SRVMask));
	Spout->Texture = Texture;  // 舊的一張到這裡才放掉
	Spout->Size = Size;
	Spout->Active.Edit([] { FCStringAnsi::Strncpy(reinterpret_cast<ANSICHAR*>(Spout->Active.Data), Sender, NameSize); });
	UE_LOG(LogTirSpout, Display, TEXT("TIR spout sender=%hs size=%dx%d"), Sender, Size.X, Size.Y);
	return true;
}

void Send(SWindow& Window, ISlateViewportProvider& Provider)
{
	FRHITexture* Back = Provider.GetBackBufferResource();
	const double Now = FPlatformTime::Seconds();
	if (!Spout || Now < Spout->Retry || !Back || &Window != Sending.load())
	{
		return;
	}
	FRHICommandListImmediate& Commands = FRHICommandListExecutor::GetImmediateCommandList();
	const FIntPoint Size = Back->GetSizeXY();
	if (Back->GetFormat() != PF_B8G8R8A8 || (Size != Spout->Size && !Resize(Size)))
	{
		Spout->Retry = Now + 1;
		UE_LOG(LogTirSpout, Warning, TEXT("TIR spout 暫時無法輸出，1 秒後再試，畫面格式 %d"), int32(Back->GetFormat()));
		return;
	}
	Commands.Transition({FRHITransitionInfo(Back, ERHIAccess::Unknown, ERHIAccess::CopySrc), FRHITransitionInfo(Spout->Ready, ERHIAccess::Unknown, ERHIAccess::CopyDest)});
	Commands.CopyTexture(Back, Spout->Ready, FRHICopyTextureInfo());
	Commands.Transition({FRHITransitionInfo(Back, ERHIAccess::CopySrc, ERHIAccess::Present), FRHITransitionInfo(Spout->Ready, ERHIAccess::CopyDest, ERHIAccess::RTV)});
	// 整張不透明
	Commands.BeginRenderPass(FRHIRenderPassInfo(Spout->Ready, ERenderTargetActions::Load_Store), TEXT("TirSpout"));
	Commands.SetViewport(0, 0, 0, Size.X, Size.Y, 1);
	FClearQuadCallbacks Blend;
	Blend.PSOModifier = [](FGraphicsPipelineStateInitializer& State)
	{
		State.BlendState = TStaticBlendState<CW_ALPHA>::GetRHI();
	};
	DrawClearQuad(Commands, FLinearColor::White, Blend);
	Commands.EndRenderPass();
	Commands.Transition({FRHITransitionInfo(Spout->Ready, ERHIAccess::RTV, ERHIAccess::CopySrc), FRHITransitionInfo(Spout->Target, ERHIAccess::Unknown, ERHIAccess::CopyDest)});
	Commands.CopyTexture(Spout->Ready, Spout->Target, FRHICopyTextureInfo());
	Commands.Transition(FRHITransitionInfo(Spout->Target, ERHIAccess::CopyDest, ERHIAccess::SRVMask));
	ReleaseSemaphore(Spout->Count, 1, nullptr);
}
}

void TirSpout::Start()
{
	if (Spout || !FSlateApplication::IsInitialized() || !GDynamicRHI || RHIGetInterfaceType() != ERHIInterfaceType::D3D12)
	{
		return;
	}
	// 全部備妥才交給繪圖執行緒，沒成功就整組收掉，由呼叫端稍後再試
	const FAnsiString Name(Sender);
	TUniquePtr<FOutput> Next = MakeUnique<FOutput>();
	Next->Owner = CreateMutexA(nullptr, 1, *(Name + "_Owner"));
	const bool bTaken = !Next->Owner || GetLastError() == ERROR_ALREADY_EXISTS;
	if (!bTaken)
	{
		Next->Count = CreateSemaphoreA(nullptr, 1, MAX_int32, *(Name + "_Count_Semaphore"));
	}
	if (bTaken || !Next->Count || !Next->Names.Open("SpoutSenderNames", MaxSenders * NameSize) || !Next->Active.Open("ActiveSenderName", NameSize) || !Next->Info.Open(Name, sizeof(FSenderInfo)))
	{
		static bool bSaid = false;
		UE_CLOG(!bSaid, LogTirSpout, Warning, TEXT("TIR spout %s"), bTaken ? TEXT("已有另一個遊戲在輸出，等它關閉後接手") : TEXT("暫時無法啟用，稍後再試"));
		bSaid = true;
		Next->Info.Close();
		Next->Active.Close();
		Next->Names.Close();
		if (Next->Count) { CloseHandle(Next->Count); }
		if (Next->Owner) { CloseHandle(Next->Owner); }
		return;
	}
	Spout = MoveTemp(Next);
	UE_LOG(LogTirSpout, Display, TEXT("TIR spout 已啟用"));
	Ready = FSlateApplication::Get().GetRenderer()->OnBackBufferReadyToPresent().AddStatic(&Send);
}

void TirSpout::Only(const SWindow* Window)
{
	Sending = Window;
}

void TirSpout::Stop()
{
	if (!Spout)
	{
		return;
	}
	if (FSlateApplication::IsInitialized())
	{
		FSlateApplication::Get().GetRenderer()->OnBackBufferReadyToPresent().Remove(Ready);
	}
	FlushRenderingCommands();
	if (Spout->Names.Data && Spout->Names.Lock)
	{
		List(false);
	}
	Spout->Target.SafeRelease();
	FlushRenderingCommands();
	Spout->Info.Close();
	Spout->Active.Close();
	Spout->Names.Close();
	if (Spout->Count) { CloseHandle(Spout->Count); }
	CloseHandle(Spout->Owner);
	Spout.Reset();
}

UTextureRenderTarget2D* TirSpout::Look(const FString& Name)
{
	if (Name.IsEmpty() || !GDynamicRHI || RHIGetInterfaceType() != ERHIInterfaceType::D3D12)
	{
		return nullptr;
	}
	if (!Input)
	{
		Input = MakeShared<FInput, ESPMode::ThreadSafe>();
	}
	const double Now = FPlatformTime::Seconds();
	if (Now >= Input->Next)
	{
		Input->Next = Now + 0.5;
		FSenderInfo Info;
		TArray<FString> Names;
		Name.ParseIntoArray(Names, TEXT(","));
		const bool bFound = Names.ContainsByPredicate([&Info](const FString& One) { return FindSender(FAnsiString(StringCast<ANSICHAR>(*One).Get()), Info); });
		const EPixelFormat Format = !bFound ? PF_Unknown : Info.Format == DXGI_FORMAT_R8G8B8A8_UNORM ? PF_R8G8B8A8 :
			Info.Format == DXGI_FORMAT_B8G8R8A8_UNORM || Info.Format == 0 || Info.Format == 21 ? PF_B8G8R8A8 : PF_Unknown;  // 0 與 21 是舊版 Spout 的 BGRA
		if (Format == PF_Unknown)
		{
			UE_CLOG(Input->Handle != 0, LogTirSpout, Display, TEXT("TIR phone 沒有畫面了"));
			Blind();
			return nullptr;
		}
		const FIntPoint Size(Info.Width, Info.Height);
		if (!Input->Picture || Input->Handle != Info.Handle || Input->Picture->SizeX != Size.X || Input->Picture->SizeY != Size.Y || Input->Picture->GetFormat() != Format)
		{
			Input->Handle = Info.Handle;
			Input->bSeen = false;
			UTextureRenderTarget2D* Picture = NewObject<UTextureRenderTarget2D>();
			Picture->ClearColor = FLinearColor::Black;
			Picture->InitCustomFormat(Size.X, Size.Y, Format, false);  // 影片是 sRGB
			Picture->UpdateResourceImmediate(true);
			Input->Picture.Reset(Picture);
		}
	}
	if (!Input->Picture)
	{
		return nullptr;
	}
	UTextureRenderTarget2D* Picture = Input->Picture.Get();
	ENQUEUE_RENDER_COMMAND(TirPhone)([In = Input, To = Picture->GameThread_GetRenderTargetResource(), Handle = Input->Handle, Size = FIntPoint(Picture->SizeX, Picture->SizeY), Format = Picture->GetFormat()](FRHICommandListImmediate& Commands)
	{
		Receive(Commands, *In, To, Handle, Size, Format);
	});
	return Input->bSeen && !Input->bBad ? Picture : nullptr;
}

void TirSpout::Blind()
{
	if (!Input || !Input->Picture)
	{
		return;
	}
	ENQUEUE_RENDER_COMMAND(TirPhoneOff)([In = Input](FRHICommandListImmediate&)
	{
		In->Source.SafeRelease();
		In->Peek.Reset();
		In->Opened = 0;
	});
	Input->Picture.Reset();
	Input->Handle = 0;
	Input->bSeen = false;
}
