/**
 * @file src/product_names.h
 * @brief What sets Helios Core apart from an installed Sunshine: the names that Windows sees, and how it takes ports.
 */
#pragma once

#ifdef HELIOS_CORE
  #define PRODUCT_EXE L"HeliosCore.exe"  ///< Program that the service starts.
  #define PRODUCT_SERVICE "HeliosCore"  ///< Windows service name.
  #define PRODUCT_SERVICE_LOG L"helioscore.log"  ///< Service log in the Windows temp folder.
  #define PRODUCT_NVIDIA_PROFILE L"HeliosCore"  ///< NVIDIA driver profile name.
  #define PRODUCT_NVIDIA_EXE L"helioscore.exe"  ///< Program that the NVIDIA profile applies to.
  #define PRODUCT_DATA_FOLDER "HeliosCore"  ///< Folder in ProgramData.
  // On Windows, reusing an address lets two programs listen on one port, and either may get the client.
  // Without it, the second program to start fails instead.
  #define PRODUCT_REUSE_ADDRESS false  ///< Whether to listen on a port that is already taken.
#else
  #define PRODUCT_EXE L"Sunshine.exe"  ///< Program that the service starts.
  #define PRODUCT_SERVICE "SunshineService"  ///< Windows service name.
  #define PRODUCT_SERVICE_LOG L"sunshine.log"  ///< Service log in the Windows temp folder.
  #define PRODUCT_NVIDIA_PROFILE L"SunshineStream"  ///< NVIDIA driver profile name.
  #define PRODUCT_NVIDIA_EXE L"sunshine.exe"  ///< Program that the NVIDIA profile applies to.
  #define PRODUCT_DATA_FOLDER "Sunshine"  ///< Folder in ProgramData.
  #define PRODUCT_REUSE_ADDRESS true  ///< Whether to listen on a port that is already taken.
#endif
