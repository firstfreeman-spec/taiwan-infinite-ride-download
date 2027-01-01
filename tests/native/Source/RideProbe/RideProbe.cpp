#include "CoreMinimal.h"
#include "Modules/ModuleManager.h"
class FRideProbe : public FDefaultGameModuleImpl {
public:
    virtual void StartupModule() override {
        UE_LOG(LogTemp, Display, TEXT("TIR_NATIVE_READY %d"), int32(sizeof(void*) * 8));
    }
};
IMPLEMENT_PRIMARY_GAME_MODULE(FRideProbe, RideProbe, "RideProbe");
