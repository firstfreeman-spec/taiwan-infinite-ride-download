// 模擬 OBS 的 Spout 來源：另開一個 D3D11 程式讀遊戲送出的貼圖，確認畫面與透明度。
// 編譯：cl /O2 /EHsc /utf-8 spout_check.cpp d3d11.lib dxgi.lib
// 用法：spout_check <等候秒數> <輸出.bgra> [觀察毫秒數]；印出大小、透明像素比例、每秒新畫面數，以及觀察期間讀到透明畫面的次數
#include <windows.h>
#include <d3d11.h>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

struct Info { uint32_t handle, width, height, format, usage; uint8_t text[256]; uint32_t partner; };

int main(int count, char** args)
{
	const char* name = "TaiwanInfiniteRide";
	const int wait = count > 1 ? atoi(args[1]) : 30;
	Info* info = nullptr;
	bool listed = false;
	for (int i = 0; i < wait * 10 && !(info && info->handle && listed); i++, Sleep(100))
	{
		HANDLE map = OpenFileMappingA(FILE_MAP_READ, FALSE, name);
		HANDLE names = OpenFileMappingA(FILE_MAP_READ, FALSE, "SpoutSenderNames");
		if (map && !info) info = (Info*)MapViewOfFile(map, FILE_MAP_READ, 0, 0, sizeof(Info));
		if (const char* list = names ? (const char*)MapViewOfFile(names, FILE_MAP_READ, 0, 0, 0) : nullptr)
		{
			for (int k = 0; k < 16 && list[k * 256]; k++) listed |= !strcmp(list + k * 256, name);
			UnmapViewOfFile(list);
		}
		if (names) CloseHandle(names);
	}
	if (!info || !info->handle || !listed) { puts("no sender"); return 1; }
	ID3D11Device* device; ID3D11DeviceContext* context; ID3D11Texture2D *shared, *copy;
	if (FAILED(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr, D3D11_CREATE_DEVICE_BGRA_SUPPORT, nullptr, 0, D3D11_SDK_VERSION, &device, nullptr, &context)) ||
		FAILED(device->OpenSharedResource((HANDLE)(uintptr_t)info->handle, __uuidof(ID3D11Texture2D), (void**)&shared))) { puts("cannot open"); return 2; }
	D3D11_TEXTURE2D_DESC desc;
	shared->GetDesc(&desc);
	desc.Usage = D3D11_USAGE_STAGING; desc.BindFlags = 0; desc.MiscFlags = 0; desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
	device->CreateTexture2D(&desc, nullptr, &copy);
	HANDLE frames = OpenSemaphoreA(SEMAPHORE_ALL_ACCESS, FALSE, "TaiwanInfiniteRide_Count_Semaphore");
	auto number = [&] { LONG n = 0; WaitForSingleObject(frames, 0); ReleaseSemaphore(frames, 1, &n); return n; };
	const LONG first = number();
	const ULONGLONG began = GetTickCount64();
	// 觀察期間不停讀取中央與四角，抓只出現一瞬間的透明畫面
	D3D11_TEXTURE2D_DESC tiny = desc;
	tiny.Width = 5; tiny.Height = 1;
	ID3D11Texture2D* dots;
	device->CreateTexture2D(&tiny, nullptr, &dots);
	const UINT px[] = {desc.Width / 2, 8, desc.Width - 9, 8, desc.Width - 9}, py[] = {desc.Height / 2, 8, 8, desc.Height - 9, desc.Height - 9};
	const ULONGLONG length = count > 3 ? atoi(args[3]) : 3000;
	size_t reads = 0, flashes = 0;
	while (GetTickCount64() - began < length)
	{
		for (UINT i = 0; i < 5; i++)
		{
			const D3D11_BOX box = {px[i], py[i], 0, px[i] + 1, py[i] + 1, 1};
			context->CopySubresourceRegion(dots, 0, i, 0, 0, shared, 0, &box);
		}
		D3D11_MAPPED_SUBRESOURCE dot;
		if (FAILED(context->Map(dots, 0, D3D11_MAP_READ, 0, &dot))) { puts("cannot read"); return 3; }
		bool gone = false;
		for (int i = 0; i < 5; i++) gone |= ((const uint8_t*)dot.pData)[i * 4 + 3] != 255;
		context->Unmap(dots, 0);
		reads++;
		flashes += gone;
	}
	const double rate = (number() - first) * 1000.0 / (GetTickCount64() - began);
	context->CopyResource(copy, shared);
	D3D11_MAPPED_SUBRESOURCE data;
	if (FAILED(context->Map(copy, 0, D3D11_MAP_READ, 0, &data))) { puts("cannot read"); return 3; }
	FILE* file = count > 2 ? fopen(args[2], "wb") : nullptr;
	size_t clear = 0, solid = 0;
	for (UINT y = 0; y < desc.Height; y++)
	{
		const uint8_t* row = (const uint8_t*)data.pData + y * data.RowPitch;
		for (UINT x = 0; x < desc.Width; x++) { clear += row[x * 4 + 3] == 0; solid += row[x * 4 + 3] == 255; }
		if (file) fwrite(row, 4, desc.Width, file);
	}
	if (file) fclose(file);
	const double all = double(desc.Width) * desc.Height / 100;
	printf("size=%ux%u format=%u fps=%.1f clear=%.2f%% solid=%.2f%% reads=%zu flashes=%zu\n", desc.Width, desc.Height, desc.Format, rate, clear / all, solid / all, reads, flashes);
}
