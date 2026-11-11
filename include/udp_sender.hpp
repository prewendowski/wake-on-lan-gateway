#pragma once

#include "wol.hpp"

#include <lwip/netif.h>
#include <lwip/udp.h>

namespace udp_sender
{

	inline err_t send(const std::uint8_t packet[wol::packet_size])
	{
		auto* interface = netif_default;
		if (interface == nullptr || !netif_is_up(interface) || !netif_is_link_up(interface) ||
			ip4_addr_isany_val(*netif_ip4_addr(interface)))
		{
			return ERR_RTE;
		}
		auto* socket = udp_new();
		if (socket == nullptr)
		{
			return ERR_MEM;
		}
		ip_set_option(socket, SOF_BROADCAST);
		ip_addr_t destination;
		IP_ADDR4(&destination, 0, 0, 0, 0);
		ip_2_ip4(&destination)->addr = netif_ip4_addr(interface)->addr | ~netif_ip4_netmask(interface)->addr;
		auto* buffer = pbuf_alloc(PBUF_TRANSPORT, wol::packet_size, PBUF_RAM);
		err_t result = ERR_MEM;
		if (buffer != nullptr)
		{
			result = pbuf_take(buffer, packet, wol::packet_size);
			if (result == ERR_OK)
			{
				result = udp_sendto_if(socket, buffer, &destination, 9, interface);
			}
			pbuf_free(buffer);
		}
		udp_remove(socket);
		return result;
	}

} // namespace udp_sender
