if(APPLE)
  enable_language(OBJCXX)
endif()

# Set the minimum version of CMake and the deployment target for macOS
set(CMAKE_OSX_DEPLOYMENT_TARGET "10.15" CACHE STRING "Minimum OS X deployment version")


# Set the C++ standard and enable the MSVC parallel build option
set(CMAKE_CXX_STANDARD 20 CACHE STRING "The C++ standard to use")
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_C_STANDARD 11 CACHE STRING "The C standard to use")

# Automatically select the game target (for Visual Studio, etc.)
set_property(DIRECTORY ${CMAKE_SOURCE_DIR} PROPERTY VS_STARTUP_PROJECT
                                                      ${PROJECT_NAME})

# Add a custom module path to locate additional CMake modules
list(APPEND CMAKE_MODULE_PATH "${CMAKE_SOURCE_DIR}/cmake/modules")

################################################################################
# Set target arch type if empty. Visual studio solution generator provides it.
################################################################################
if (CMAKE_SYSTEM_NAME STREQUAL "Windows")
  # Prefer the target, not the host (VS can cross-compile in either direction).
  set(SK_WINDOWS_ARCH "${CMAKE_VS_PLATFORM_NAME}")
  if(NOT SK_WINDOWS_ARCH)
    set(SK_WINDOWS_ARCH "${CMAKE_CXX_COMPILER_ARCHITECTURE_ID}")
  endif()
  if(NOT SK_WINDOWS_ARCH)
    set(SK_WINDOWS_ARCH "${CMAKE_SYSTEM_PROCESSOR}")
  endif()

  string(TOLOWER "${SK_WINDOWS_ARCH}" SK_WINDOWS_ARCH)
  if(SK_WINDOWS_ARCH MATCHES "^(aarch64|arm64)$")
    set(SK_WINDOWS_ARCH arm64)
  elseif(SK_WINDOWS_ARCH MATCHES "^(amd64|x86_64|x64)$")
    set(SK_WINDOWS_ARCH x64)
  elseif(SK_WINDOWS_ARCH MATCHES "^(win32|x86|i.86)$")
    set(SK_WINDOWS_ARCH x86)
  else()
    message(FATAL_ERROR "Unsupported Windows target: ${SK_WINDOWS_ARCH}")
  endif()
  message(STATUS "Windows target: ${SK_WINDOWS_ARCH}")
endif()
