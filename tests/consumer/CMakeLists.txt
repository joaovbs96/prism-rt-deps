cmake_minimum_required(VERSION 3.24)
project(prism_rt_deps_consumer CXX)

# Configure with -DCMAKE_PREFIX_PATH=<prefix> only (the prefix of fetch_deps.py; run.sh also names the
# prefix's Python on Windows), on a prefix that was moved: this proves the installed CMake packages carry
# no build-machine paths.
option(CONSUMER_USD "Also use OpenUSD and MaterialX (the usd groups)" ON)
option(CONSUMER_USD_IMAGING "Also use Hydra's task library and usdImagingGL (usd-py312: Storm and GL)" OFF)
option(CONSUMER_MDL "Also include the MDL SDK headers (the mdl group)" ON)
option(CONSUMER_OPENVDB "Also use OpenVDB and NanoVDB (the openvdb group)" OFF)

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
if(CONSUMER_OPENVDB)
  find_package(OpenVDB CONFIG REQUIRED COMPONENTS openvdb nanovdb)
  target_compile_definitions(consumer PRIVATE CONSUMER_OPENVDB=1)
  # NanoVDB's headers test __cplusplus, which MSVC keeps at C++98 without this option.
  target_compile_options(consumer PRIVATE $<$<CXX_COMPILER_ID:MSVC>:/Zc:__cplusplus>)
  target_link_libraries(consumer PRIVATE OpenVDB::openvdb OpenVDB::nanovdb)
endif()

# Every package comes from the prefix, not from the machine.
foreach(_package TBB OpenImageIO OpenColorIO embree OpenImageDenoise pxr MaterialX OpenVDB)
  if(${_package}_DIR)
    cmake_path(IS_PREFIX CMAKE_PREFIX_PATH "${${_package}_DIR}" NORMALIZE _inside)
    if(NOT _inside)
      message(FATAL_ERROR "${_package} was found outside the prefix: ${${_package}_DIR}")
    endif()
  endif()
endforeach()

enable_testing()
add_test(NAME consumer COMMAND consumer)
set(_tests consumer)
if(CONSUMER_USD_IMAGING)
  # usd-py312: the interpreter pxrConfig.cmake names must be in the prefix and import USD's bindings.
  find_package(Python3 REQUIRED COMPONENTS Interpreter Development)
  foreach(_path "${Python3_EXECUTABLE}" ${Python3_INCLUDE_DIRS})
    cmake_path(IS_PREFIX CMAKE_PREFIX_PATH "${_path}" NORMALIZE _inside)
    if(NOT _inside)
      message(FATAL_ERROR "Python was found outside the prefix: ${_path}")
    endif()
  endforeach()
  add_test(NAME consumer_python COMMAND "${Python3_EXECUTABLE}" -c "from pxr import Usd")
  set_tests_properties(consumer_python PROPERTIES ENVIRONMENT "PYTHONPATH=${CMAKE_PREFIX_PATH}/lib/python")
  if(WIN32)
    # Without it OpenUSD searches all of PATH before System32, and may load an old MSVC runtime from there.
    set_property(TEST consumer_python APPEND PROPERTY
      ENVIRONMENT "PXR_USD_WINDOWS_DLL_PATH=${CMAKE_PREFIX_PATH}/bin\\;${CMAKE_PREFIX_PATH}/lib")
  endif()
  list(APPEND _tests consumer_python)
endif()
if(WIN32)
  # Windows finds DLLs through PATH: bin, lib for OpenUSD's, and python for the one its bindings link.
  set_tests_properties(${_tests} PROPERTIES ENVIRONMENT_MODIFICATION
    "PATH=path_list_prepend:${CMAKE_PREFIX_PATH}/python;PATH=path_list_prepend:${CMAKE_PREFIX_PATH}/lib;PATH=path_list_prepend:${CMAKE_PREFIX_PATH}/bin")
endif()
