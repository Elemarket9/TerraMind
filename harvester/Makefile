CXX ?= g++
CXXFLAGS ?= -O2 -Wall -Wextra -Wpedantic
CPPFLAGS += -Isrc
LDLIBS += -lcurl -lcrypto
.PHONY: all clean
all: build/terramind_harvester
build/terramind_harvester: src/main.cpp src/core/sha256.cpp src/core/sha256.hpp
	@mkdir -p build
	$(CXX) -std=c++20 $(CPPFLAGS) $(CXXFLAGS) src/main.cpp src/core/sha256.cpp $(LDFLAGS) $(LDLIBS) -o $@
clean:
	rm -rf build
