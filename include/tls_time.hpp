#pragma once

#include <cstdint>
#include <ctime>

extern "C" void firmware_set_time(std::uint32_t seconds);

namespace tls_time
{
	void initialize();
	bool ready();
	std::time_t now(std::time_t* result);
} // namespace tls_time
