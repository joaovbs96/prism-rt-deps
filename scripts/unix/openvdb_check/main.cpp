// Writes a Blosc-compressed .vdb, reads it back, converts it with
// nanovdb::tools::createNanoGrid and checks values through a ReadAccessor.
#include <openvdb/openvdb.h>
#include <openvdb/io/File.h>
#include <nanovdb/NanoVDB.h>
#include <nanovdb/tools/CreateNanoGrid.h>

#include <cmath>
#include <cstdio>

int main(int argc, char** argv)
{
    if (argc != 2) {
        std::fprintf(stderr, "usage: openvdb_check <file.vdb>\n");
        return 2;
    }
    openvdb::initialize();
    auto value = [](int i, int j, int k) { return float(i) + 10.0f * float(j) + 100.0f * float(k); };

    auto grid = openvdb::FloatGrid::create(0.0f);
    grid->setName("density");
    auto accessor = grid->getAccessor();
    for (int i = -8; i < 8; ++i)
        for (int j = -8; j < 8; ++j)
            for (int k = -8; k < 8; ++k) accessor.setValue(openvdb::Coord(i, j, k), value(i, j, k));
    {
        openvdb::io::File file(argv[1]);
        file.setCompression(openvdb::io::COMPRESS_BLOSC | openvdb::io::COMPRESS_ACTIVE_MASK);
        file.write({grid});
        file.close();
    }

    openvdb::io::File file(argv[1]);
    file.open();
    auto read = openvdb::gridPtrCast<openvdb::FloatGrid>(file.readGrid("density"));
    file.close();
    if (!read || read->activeVoxelCount() != 16 * 16 * 16) {
        std::fprintf(stderr, "error: the grid read back is missing or incomplete\n");
        return 1;
    }

    auto handle = nanovdb::tools::createNanoGrid(*read);
    const nanovdb::NanoGrid<float>* nano = handle.grid<float>();
    if (!nano) {
        std::fprintf(stderr, "error: no NanoVDB float grid\n");
        return 1;
    }
    auto nanoAccessor = nano->getAccessor();
    int checked = 0;
    for (int i = -9; i <= 8; ++i)
        for (int j = -9; j <= 8; ++j)
            for (int k = -9; k <= 8; ++k) {
                const bool inside = i >= -8 && i < 8 && j >= -8 && j < 8 && k >= -8 && k < 8;
                const float expected = inside ? value(i, j, k) : 0.0f;
                const float got = nanoAccessor.getValue(nanovdb::Coord(i, j, k));
                if (got != expected || nanoAccessor.isActive(nanovdb::Coord(i, j, k)) != inside) {
                    std::fprintf(stderr, "error: (%d %d %d) is %g, expected %g\n", i, j, k, got, expected);
                    return 1;
                }
                ++checked;
            }
    std::printf("openvdb_check: %s, %d NanoVDB samples match (OpenVDB %s, NanoVDB %u.%u.%u)\n", argv[1], checked,
                openvdb::getLibraryVersionString(), NANOVDB_MAJOR_VERSION_NUMBER,
                NANOVDB_MINOR_VERSION_NUMBER, NANOVDB_PATCH_VERSION_NUMBER);
    return 0;
}
