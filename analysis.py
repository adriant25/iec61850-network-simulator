# analysis.py

from collections import defaultdict
import re

def calculate_throughput_and_delay(throughput_logs, delay_logs, equipment_info, switch_names, simulation_time, direction, bus_suffix=""):
    """
    Calculates throughput and average delay for each link.
    It also resolves trunk link names to show the switch pair they connect.
    """
    throughput_results = {}
    delay_results = {}

    for link_name, packets in throughput_logs.items():
        # Accumulator for bits per priority
        bits_per_priority = defaultdict(int)

        for size, priority, start_time, end_time in packets:
            bits_per_priority[priority] += size * 8  # convert bytes to bits

        # Calculate throughput per priority in Mbps
        throughput_per_priority = {}
        total_bits = 0
        for prio in range(1, 8):
            bits = bits_per_priority[prio]
            throughput = bits / simulation_time / 1e6  # Mbps
            throughput_per_priority[f"Priority {prio}"] = throughput
            total_bits += bits

        throughput_per_priority["Total"] = total_bits / simulation_time / 1e6  # Total Mbps

        # Calculate average delay
        delay_values = delay_logs.get(link_name, [])
        average_delay = sum(delay_values) / len(delay_values) if delay_values else 0

        # Resolve link name (especially for trunk links)
        base_switch = switch_names[equipment_info[link_name][2]]

        match = re.search(r"(TRUNK LINK (\d+))\.(\d+)", link_name)
        if match:
            trunk_base = match.group(1)
            side = match.group(3)
            opposite_side = "2" if side == "1" else "1"
            complementary_trunk = f"{trunk_base}.{opposite_side}"

            if complementary_trunk in equipment_info:
                partner_switch = switch_names[equipment_info[complementary_trunk][2]]
                # For trunk links, the direction is always from one switch to another.
                # For input throughput, the packet is coming *from* the partner switch.
                # For output throughput, the packet is going *to* the partner switch.
                from_node = base_switch if direction == 'output' else partner_switch
                to_node = partner_switch if direction == 'output' else base_switch
                key = (f"{from_node}_{bus_suffix}", f"{to_node}_{bus_suffix}")
            else:
                print(f"⚠️ Complementary trunk for {link_name} not found. Using base switch name.")
                key = (link_name, f"{base_switch}_{bus_suffix}")
        else:
            # For regular equipment links, direction matters.
            from_node = link_name if direction == 'input' else f"{base_switch}_{bus_suffix}"
            to_node = f"{base_switch}_{bus_suffix}" if direction == 'input' else link_name
            key = (from_node, to_node)

        throughput_results[key] = throughput_per_priority
        delay_results[key] = average_delay # The key is already correctly formed with suffixes

    return throughput_results, delay_results


def calculate_average_processing_time(processing_logs):
    """Calculates the average processing time for each switch."""
    results = {}
    for switch, logs in processing_logs.items():
        if not logs:
            results[switch] = 0
            continue
        time_sum = sum(log[0] for log in logs)
        average = time_sum / len(logs)
        results[switch] = average
    return results


def calculate_average_queue_size(queue_logs):
    """Calculates the average queue size (in bytes) for each switch."""
    results = {}
    for switch, logs in queue_logs.items():
        if not logs:
            results[switch] = [0.0] * 8  # 7 priorities + total
            continue

        n = len(logs)
        sum_values = [0.0] * 8  # Index 0-6 for priorities 1-7, index 7 for total

        for row in logs:
            for i in range(8):  # Ignore time (index 8)
                sum_values[i] += row[i]

        average = [s / n for s in sum_values]
        results[switch] = average
    return results


def calculate_average_port_queue_size(port_queue_logs, equipment_info, switch_names, bus_suffix=""):
    """
    Calculates the average queue size per priority for each input port/link.
    Resolves TRUNK LINK names to the switch pair they connect.
    """
    results = {}

    for link_name, logs in port_queue_logs.items():
        if not logs:
            results[link_name] = [0.0] * 8
            continue

        n = len(logs)
        sum_values = [0.0] * 8  # 7 priorities + total
        for row in logs:
            for i in range(8):  # The 7 priorities + the sum
                sum_values[i] += row[i]

        average = [s / n for s in sum_values]

        # Resolve link name to switch pair for trunk links
        base_switch = switch_names[equipment_info[link_name][2]]

        match = re.search(r"(TRUNK LINK (\d+))\.(\d+)", link_name)
        if match:
            trunk_base = match.group(1)
            side = match.group(3)
            opposite_side = "2" if side == "1" else "1"
            complementary_trunk = f"{trunk_base}.{opposite_side}"

            if complementary_trunk in equipment_info:
                partner_switch = switch_names[equipment_info[complementary_trunk][2]]
                key = (base_switch + bus_suffix, partner_switch + bus_suffix)
            else:
                print(f"⚠️ Complementary trunk for {link_name} not found, using base switch name.")
                key = (link_name, base_switch + bus_suffix)
        else:
            key = (link_name, base_switch + bus_suffix)

        results[key] = average

    return results


def calculate_flow_kpis(arrived_packets, lost_packets_input, lost_packets_output, equipment_info, switch_names, traffic_dfs):
    """
    Calculates all per-flow KPIs: end-to-end delay, throughput, and packet loss rate (PLR).
    This function is optimized to first map flows to their destinations and then process packets.
    
    Args:
        arrived_packets (dict): Dictionary of packets that reached their destination.
        lost_packets_input (dict): Dictionary of packets lost at input ports.
        lost_packets_output (dict): Dictionary of packets lost at output ports.
        equipment_info (dict): Information about each piece of equipment.
        switch_names (list): List of switch names.
        traffic_dfs (dict): Dictionary containing the traffic DataFrames.
    
    Returns:
        tuple: A tuple containing:
            - flow_kpis (dict): KPIs per flow.
            - lost_packets_by_flow (dict): Lost packets grouped by their intended flow.
    """
    flow_kpis = {}
    lost_packets_by_flow = defaultdict(list)
    all_packets_by_flow = defaultdict(lambda: {'arrived': [], 'lost': []})

    # 1. Create a map from (source, type, flow_id) to a list of destinations
    flow_destination_map = defaultdict(list)
    for df_name, df in traffic_dfs.items():
        if df is None or df.empty: continue
        for _, row in df.iterrows():
            source, flow_id, dests = row["SOURCE"], row["FLOW ID"], row["DESTINATION(S)"]
            traffic_type = "SV" if "sv" in df_name else "GOOSE"
            flow_destination_map[(source, traffic_type, flow_id)].extend(dests)

    # 2. Group all packets (arrived and lost) by their intended flow path
    # Group arrived packets
    for dest, packets in arrived_packets.items():
        for p in packets:
            source, traffic_type, flow_id_val = p[3], p[4], p[5]
            # --- PTP Flow Consolidation ---
            # For PTP, group by message type (e.g., "Announce") instead of sequential ID.
            if "PTP" in traffic_type:
                flow_key = (source, traffic_type, traffic_type, dest)
            else:
                flow_key = (source, traffic_type, flow_id_val, dest)
            all_packets_by_flow[flow_key]['arrived'].append(p)

    # Group lost packets from output ports
    for port_name, lost_list in lost_packets_output.items():
        is_trunk = "TRUNK LINK" in port_name
        for p in lost_list:
            source, traffic_type, flow_id_val = p[3], p[4], p[5]
            if is_trunk:
                # Find all destinations for this flow that are on the other side of the trunk
                match = re.search(r"(TRUNK LINK (\d+))\.(\d+)", port_name)
                trunk_base, _, side = match.groups()
                opposite_trunk = f"{trunk_base}.{'2' if side == '1' else '1'}"
                remote_switch_id = equipment_info.get(opposite_trunk, [None, None, -1])[2]
                
                possible_dests = flow_destination_map.get((source, traffic_type, flow_id_val), [])
                for dest in possible_dests:
                    if equipment_info.get(dest, [None, None, -1])[2] == remote_switch_id:
                        flow_key = (source, traffic_type, flow_id_val, dest)
                        all_packets_by_flow[flow_key]['lost'].append(p)
                        lost_packets_by_flow[flow_key].append(p)
            else: # Not a trunk link, destination is the port name
                flow_key = (source, traffic_type, flow_id_val, port_name)
                all_packets_by_flow[flow_key]['lost'].append(p)
                lost_packets_by_flow[flow_key].append(p)

    # Group lost packets from input ports (attribute to all possible destinations)
    for lost_list in lost_packets_input.values():
        for p in lost_list:
            source, traffic_type, flow_id_val = p[3], p[4], p[5]
            possible_dests = flow_destination_map.get((source, traffic_type, flow_id_val), [])
            for dest in possible_dests:
                flow_key = (source, traffic_type, flow_id_val, dest)
                all_packets_by_flow[flow_key]['lost'].append(p)
                lost_packets_by_flow[flow_key].append(p)

    # 3. Calculate KPIs for each flow
    for flow_id, data in all_packets_by_flow.items():
        flow_packets = data['arrived']
        packet_count = len(flow_packets)
        
        # --- Calculate Delay and Throughput ---
        total_delay = 0.0
        individual_delays = []
        average_delay_us = -1.0
        max_delay_us = -1.0
        average_jitter_us = 0.0
        max_jitter_us = 0.0
        throughput_mbps = 0.0

        if packet_count > 0:
            try:
                # Sort packets by arrival time to correctly calculate inter-packet jitter
                flow_packets.sort(key=lambda p: p[-1])
                for p in flow_packets:
                    arrival_time = p[-1]
                    creation_time = 0
                    packet_type = p[4]

                    if packet_type == "SV": # Creation time is at index 8 for SV
                        creation_time = p[8]
                    elif packet_type == "GOOSE": # Creation time is at index 9 for GOOSE
                        creation_time = p[9]
                    elif "PTP" in packet_type: # Creation time is at index 7 for PTP
                        creation_time = p[7]
                    
                    delay = arrival_time - creation_time
                    individual_delays.append(delay)
                    total_delay += delay
                
                average_delay_us = (total_delay / packet_count) * 1_000_000
                max_delay_us = max(individual_delays) * 1_000_000 if individual_delays else -1.0

                # Calculate Jitter if there are at least two packets
                if packet_count > 1:
                    jitters = [abs(individual_delays[i] - individual_delays[i-1]) for i in range(1, packet_count)]
                    average_jitter_us = (sum(jitters) / len(jitters)) * 1_000_000 if jitters else 0.0
                    max_jitter_us = max(jitters) * 1_000_000 if jitters else 0.0

            except IndexError:
                print(f"Warning: Unexpected packet structure for flow {flow_id}. Could not calculate delay.")

            if packet_count > 1:
                arrival_times = [p[-1] for p in flow_packets]
                # Ensure there are at least two different arrival times to calculate duration
                if len(set(arrival_times)) > 1:
                    duration = max(arrival_times) - min(arrival_times)
                else:
                    duration = 0
                total_bytes = sum(p[0] for p in flow_packets)  # Packet size is at index 0
                
                if duration > 0:
                    throughput_mbps = (total_bytes * 8) / duration / 1_000_000


        # --- Calculate Packet Loss ---
        total_lost = len(data['lost'])
        total_expected = packet_count + total_lost

        if total_expected > 0:
            plr_total = total_lost / total_expected
            # The detailed input/output loss is no longer calculated this way
            plr_input = -1.0
            plr_output = -1.0
        else:
            plr_total, plr_input, plr_output = 0.0, 0.0, 0.0

        # --- Store all KPIs ---
        source, traffic_type, flow_id_val, dest = flow_id
        # --- PTP Flow Consolidation ---
        # Create a clean key for the final report.
        if "PTP" in traffic_type:
            # For PTP, the flow_id_val is the full message type.
            kpi_key = f"{traffic_type} | {source} -> {dest} | {flow_id_val}"
        else:
            kpi_key = f"{traffic_type} | {source} -> {dest} | {flow_id_val}"

        flow_kpis[kpi_key] = {
            "source": source,
            "destination": dest,
            "average_delay_us": average_delay_us,
            "max_delay_us": max_delay_us,
            "throughput_mbps": throughput_mbps,
            "average_jitter_us": average_jitter_us,
            "max_jitter_us": max_jitter_us,
            "received_count": packet_count,
            "lost_count": total_lost,
            "PLR_total": plr_total,
            "PLR_input": plr_input,
            "PLR_output": plr_output,
        }
            
    return flow_kpis, lost_packets_by_flow
