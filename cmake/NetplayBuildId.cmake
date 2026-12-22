# The peer ID must be identical across target architectures. Never identify two
# different local ports by the same generic "-dirty" suffix.
set(PATHSPEC . ":(exclude)docs" ":(exclude)tools" ":(exclude)tests" ":(exclude)*.md")
execute_process(COMMAND git log -1 --format=%h --abbrev=12 -- ${PATHSPEC} WORKING_DIRECTORY ${SRC}
                OUTPUT_VARIABLE ID OUTPUT_STRIP_TRAILING_WHITESPACE ERROR_QUIET)
execute_process(COMMAND git diff --no-ext-diff --no-color --binary HEAD -- ${PATHSPEC}
                WORKING_DIRECTORY "${SRC}" OUTPUT_VARIABLE changes RESULT_VARIABLE result ERROR_QUIET)
execute_process(COMMAND git ls-files --others --exclude-standard -- src include courses cmake
                WORKING_DIRECTORY "${SRC}" OUTPUT_VARIABLE added OUTPUT_STRIP_TRAILING_WHITESPACE ERROR_QUIET)
if(NOT ID OR NOT result EQUAL 0)
  # Source tarballs have no commit metadata. Fingerprint their game code.
  set(ID "source")
  file(GLOB_RECURSE files RELATIVE "${SRC}" "${SRC}/src/*" "${SRC}/include/*" "${SRC}/courses/*"
       "${SRC}/cmake/*.cmake" "${SRC}/libultraship/src/*" "${SRC}/libultraship/include/*")
  list(APPEND files CMakeLists.txt)
  set(changes "")
else()
  string(REPLACE "\n" ";" files "${added}")
endif()
foreach(path IN LISTS files)
  file(SHA256 "${SRC}/${path}" digest)
  string(APPEND changes "${path}:${digest}\n")
endforeach()
if(NOT changes STREQUAL "")
  string(SHA256 digest "${changes}")
  string(SUBSTRING "${digest}" 0 16 digest)
  set(ID "${ID}-${digest}")
endif()
file(CONFIGURE OUTPUT "${OUT}" CONTENT "#define NETPLAY_BUILD_ID \"${ID}-strictfp\"\n" @ONLY)
