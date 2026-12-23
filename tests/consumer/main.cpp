// Uses one function of each library the groups ship, so a missing or mislinked library fails here.
#include <OpenColorIO/OpenColorIO.h>
#include <OpenImageIO/imageio.h>
#include <OpenImageDenoise/oidn.hpp>
#include <embree4/rtcore.h>
#include <oneapi/tbb/parallel_for.h>

#ifdef CONSUMER_USD
#include <MaterialXCore/Document.h>
#include <pxr/usd/usd/stage.h>
#endif
#ifdef CONSUMER_USD_IMAGING
#include <pxr/imaging/hdx/tokens.h>
#include <pxr/usdImaging/usdImagingGL/engine.h>
#endif
#ifdef CONSUMER_OPENVDB
#include <nanovdb/tools/CreateNanoGrid.h>
#include <openvdb/openvdb.h>
#endif

#include <atomic>
#include <cstdio>

// OpenColorIO.h names this alias only in its documentation.
namespace OCIO = OCIO_NAMESPACE;

int main() {
    int failures = 0;

    std::atomic<int> sum{0};
    tbb::parallel_for(0, 100, [&](int i) { sum += i; });
    if (sum != 4950) { std::puts("tbb: wrong sum"); ++failures; }

    RTCDevice device = rtcNewDevice(nullptr);
    if (!device) { std::puts("embree: no device"); ++failures; } else { rtcReleaseDevice(device); }

    oidn::DeviceRef denoiser = oidn::newDevice(oidn::DeviceType::CPU);
    denoiser.commit();
    const char* error = nullptr;
    if (denoiser.getError(error) != oidn::Error::None) { std::puts("oidn: device error"); ++failures; }

    OIIO::ImageSpec spec(8, 8, 3, OIIO::TypeDesc::FLOAT);
    if (spec.width != 8) { std::puts("oiio: bad spec"); ++failures; }

    OCIO::ConstConfigRcPtr config = OCIO::Config::CreateRaw();
    if (!config) { std::puts("ocio: no config"); ++failures; }

#ifdef CONSUMER_USD
    auto stage = pxr::UsdStage::CreateInMemory();
    if (!stage) { std::puts("usd: no stage"); ++failures; }
    MaterialX::DocumentPtr doc = MaterialX::createDocument();
    if (!doc) { std::puts("materialx: no document"); ++failures; }
#endif
#ifdef CONSUMER_USD_IMAGING
    if (pxr::HdxPrimitiveTokens->colorCorrectionTask.IsEmpty()) { std::puts("hdx: no tokens"); ++failures; }
    if (pxr::UsdImagingGLEngine::GetRendererPlugins().empty()) { std::puts("usdImagingGL: no renderer plugins"); ++failures; }
#endif
#ifdef CONSUMER_OPENVDB
    openvdb::initialize();
    auto grid = openvdb::FloatGrid::create(0.0f);
    grid->getAccessor().setValue(openvdb::Coord(1, 2, 3), 4.0f);
    auto nano = nanovdb::tools::createNanoGrid(*grid);
    if (nano.grid<float>()->getAccessor().getValue(nanovdb::Coord(1, 2, 3)) != 4.0f) { std::puts("openvdb: wrong value"); ++failures; }
#endif

    std::puts(failures ? "consumer: FAILED" : "consumer: ok");
    return failures ? 1 : 0;
}
