cmake_minimum_required(VERSION 3.24)
project(prism_rt_deps_consumer CXX)

# Configure with -DCMAKE_PREFIX_PATH=<prefix> only (the prefix of fetch_deps.py), on a prefix that was
# moved: this proves the installed CMake packages carry no build-machine paths.
option(CONSUMER_USD "Also use OpenUSD and MaterialX (the usd groups)" ON)
option(CONSUMER_USD_IMAGING "Also use Hydra's task library and usdImagingGL (usd-py312: Storm and GL)" OFF)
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
  if(CONSUMER_USD_IMAGING)
    # garch links OpenGL::GL, which pxrConfig.cmake leaves to its consumers to find.
    find_package(OpenGL REQUIRED)
  endif()
  find_package(pxr REQUIRED)
  find_package(MaterialX REQUIRED)
  target_compile_definitions(consumer PRIVATE CONSUMER_USD=1)
  target_link_libraries(consumer PRIVATE usd MaterialXCore MaterialXFormat)
  if(CONSUMER_USD_IMAGING)
    # Their usage requirements name OpenColorIO and oneTBB from the base group: a path that does not
    # resolve inside the prefix fails the configure here.
    target_compile_definitions(consumer PRIVATE CONSUMER_USD_IMAGING=1)
    target_link_libraries(consumer PRIVATE hdx usdImagingGL)
  endif()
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
if(CONSUMER_USD_IMAGING)
  # usd-py312: the interpreter pxrConfig.cmake names must be in the prefix and import USD's bindings.
  find_package(Python3 REQUIRED COMPONENTS Interpreter Development)
  add_test(NAME consumer_python COMMAND "${Python3_EXECUTABLE}" -c "from pxr import Usd")
  set(_python_env "PYTHONPATH=${CMAKE_PREFIX_PATH}/lib/python")
  if(WIN32)
    string(APPEND _python_env ";PATH=${CMAKE_PREFIX_PATH}/bin\;$ENV{PATH}")
  endif()
  set_tests_properties(consumer_python PROPERTIES ENVIRONMENT "${_python_env}")
endif()
