cmake_minimum_required(VERSION 3.24)
project(prism_rt_deps_consumer CXX)

# Configure with -DCMAKE_PREFIX_PATH=<prefix> only (the prefix of fetch_deps.py), on a prefix that was
# moved: this proves the installed CMake packages carry no build-machine paths.
option(CONSUMER_USD "Also use OpenUSD and MaterialX (the usd groups)" ON)
option(CONSUMER_MDL "Also include the MDL SDK headers (the mdl group)" ON)

find_package(TBB REQUIRED)
find_package(OpenImageIO REQUIRED)
find_package(OpenColorIO REQUIRED)
find_package(embree 4 REQUIRED)
find_package(OpenImageDenoise REQUIRED)

add_executable(consumer main.cpp)
target_compile_features(consumer PRIVATE cxx_std_20)
target_link_libraries(consumer PRIVATE TBB::tbb OpenImageIO::OpenImageIO OpenColorIO::OpenColorIO embree OpenImageDenoise)

if(CONSUMER_USD)
  find_package(pxr REQUIRED)
  find_package(MaterialX REQUIRED)
  target_compile_definitions(consumer PRIVATE CONSUMER_USD=1)
  target_link_libraries(consumer PRIVATE usd MaterialXCore MaterialXFormat)
endif()
if(CONSUMER_MDL)
  find_path(MDL_INCLUDE_DIR mi/neuraylib/version.h PATH_SUFFIXES include REQUIRED)
  target_compile_definitions(consumer PRIVATE CONSUMER_MDL=1)
  target_include_directories(consumer PRIVATE "${MDL_INCLUDE_DIR}")
endif()

enable_testing()
add_test(NAME consumer COMMAND consumer)
if(WIN32)
  set_tests_properties(consumer PROPERTIES ENVIRONMENT "PATH=${CMAKE_PREFIX_PATH}/bin\;$ENV{PATH}")
endif()
