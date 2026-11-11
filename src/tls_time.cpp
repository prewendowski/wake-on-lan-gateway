#include "tls_time.hpp"

#include <mbedtls/debug.h>
#include <mbedtls/platform.h>
#include <pico/stdlib.h>

namespace
{
	std::uint32_t utc_seconds = 0;
	std::uint64_t synced_us = 0;
} // namespace

extern "C" void firmware_set_time(std::uint32_t seconds)
{
	if (seconds < 1735689600U || seconds > 4102444800U)
	{
		return;
	}
	utc_seconds = seconds;
	synced_us = time_us_64();
}

namespace tls_time
{

	void initialize()
	{
		mbedtls_debug_set_threshold(1);
		mbedtls_platform_set_time(now);
	}

	bool ready()
	{
		return utc_seconds != 0;
	}

	std::time_t now(std::time_t* result)
	{
		const auto value = ready() ? static_cast<std::time_t>(utc_seconds + (time_us_64() - synced_us) / 1000000) : 0;
		if (result != nullptr)
		{
			*result = value;
		}
		return value;
	}

} // namespace tls_time
