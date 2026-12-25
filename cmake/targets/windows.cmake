# windows specific target definitions
set_target_properties(sunshine PROPERTIES LINK_SEARCH_START_STATIC 1)
set(CMAKE_FIND_LIBRARY_SUFFIXES ".dll")
find_library(ZLIB ZLIB1)
list(APPEND SUNSHINE_EXTERNAL_LIBRARIES
        $<TARGET_OBJECTS:sunshine_rc_object>
        Windowsapp.lib
        Wtsapi32.lib
        version.lib)

if(SUNSHINE_HELIOS_CORE)
    set_target_properties(sunshine PROPERTIES OUTPUT_NAME HeliosCore)
    set_target_properties(sunshinesvc PROPERTIES OUTPUT_NAME HeliosCoreService)
    target_sources(sunshinesvc PRIVATE $<TARGET_OBJECTS:sunshine_rc_object>)
    target_sources(sunshine PRIVATE
            "${CMAKE_SOURCE_DIR}/src/helios_recorder.cpp"
            "${CMAKE_SOURCE_DIR}/src/helios_recorder.h")
endif()
