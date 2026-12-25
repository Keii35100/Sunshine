/**
 * @file src/product_names.h
 * @brief Names that Windows sees. Helios Core uses its own, so it shares nothing with an installed Sunshine.
 */
#pragma once

#ifdef HELIOS_CORE
  #define PRODUCT_EXE L"HeliosCore.exe"  ///< Program that the service starts.
  #define PRODUCT_SERVICE "HeliosCore"  ///< Windows service name.
  #define PRODUCT_SERVICE_LOG L"helioscore.log"  ///< Service log in the Windows temp folder.
  #define PRODUCT_NVIDIA_PROFILE L"HeliosCore"  ///< NVIDIA driver profile name.
  #define PRODUCT_NVIDIA_EXE L"helioscore.exe"  ///< Program that the NVIDIA profile applies to.
  #define PRODUCT_DATA_FOLDER "HeliosCore"  ///< Folder in ProgramData.
#else
  #define PRODUCT_EXE L"Sunshine.exe"  ///< Program that the service starts.
  #define PRODUCT_SERVICE "SunshineService"  ///< Windows service name.
  #define PRODUCT_SERVICE_LOG L"sunshine.log"  ///< Service log in the Windows temp folder.
  #define PRODUCT_NVIDIA_PROFILE L"SunshineStream"  ///< NVIDIA driver profile name.
  #define PRODUCT_NVIDIA_EXE L"sunshine.exe"  ///< Program that the NVIDIA profile applies to.
  #define PRODUCT_DATA_FOLDER "Sunshine"  ///< Folder in ProgramData.
#endif
