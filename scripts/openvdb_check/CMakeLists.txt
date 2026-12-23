# A consumer of an installed OpenVDB prefix: finds it through its CMake
# config, writes and reads back a .vdb and samples it through NanoVDB.
cmake_minimum_required(VERSION 3.24)
project(openvdb_check LANGUAGES C CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
find_package(OpenVDB CONFIG REQUIRED COMPONENTS openvdb nanovdb)
add_executable(openvdb_check main.cpp)
target_link_libraries(openvdb_check PRIVATE OpenVDB::openvdb OpenVDB::nanovdb)
