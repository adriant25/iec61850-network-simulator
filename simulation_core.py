# simulation_core.py

import pandas as pd
import numpy as np
import re
import bisect

# Cache for optimized DataFrame indexing 
_DF_INDEX_CACHE = {}

def generate_goose_burst_times(start_time, t_max, t_min, simulation_time):
    """
    Generates the timestamp sequence for a GOOSE burst according to IEC 61850.
    - The first two increments use t_min.
    - Subsequent intervals double until they reach t_max.
    - The sequence stops when the simulation time is reached.

    Args:
        start_time (float): The initial time of the burst.
        t_max (float): The maximum time between packets (in seconds).
        t_min (float): The minimum time between packets (in seconds).
        simulation_time (float): The total simulation time.

    Returns:
        np.array: An array of generated timestamps.
    """
    timestamps = [start_time]
    increment = t_min
    t_min_counter = 0

    while True:
        next_time = timestamps[-1] + increment

        # Ensure the increment does not exceed t_max
        if next_time - timestamps[-1] > t_max:
            next_time = timestamps[-1] + t_max

        if next_time >= simulation_time:
            break

        timestamps.append(next_time)

        # The first two increments use t_min, then the interval doubles.
        if t_min_counter < 2:
            t_min_counter += 1
        else:
            increment *= 2

    return np.array(timestamps)


def build_goose_burst_packets(flow_row, response_time, new_state, simulation_time):
    """
    Builds a burst of GOOSE packets based on a flow's definition.

    Args:
        flow_row (pd.DataFrame): A DataFrame row containing the flow information.
        response_time (float): The initial response time for the first packet.
        new_state (int): The new state value for the GOOSE flow.
        simulation_time (float): The total simulation time.

    Returns:
        tuple: A tuple containing the source equipment name and a list of generated packets.
    """
    flow_id = flow_row["FLOW ID"].values[0]
    source = flow_row["SOURCE"].values[0]
    size = flow_row["BYTES"].values[0]
    vlan = flow_row["VLAN"].values[0]
    priority = flow_row["PRIORITY"].values[0]
    t_max = flow_row["T0 (Tmax s)"].values[0]
    t_min = flow_row["T1 (Tmin ms)"].values[0] / 1000  # Convert ms to seconds

    # Generate the timestamp sequence for the burst.
    timestamps = generate_goose_burst_times(response_time, t_max, t_min, simulation_time)

    n = len(timestamps)
    sequences = np.tile(np.arange(256), n // 256 + 1)[:n]
    routes = [["Cre_" + source] for _ in range(n)]

    # Build packets as a list of tuples.
    packets = list(zip(
        [size]*n,           # Size
        [vlan]*n,           # VLAN
        [priority]*n,       # Priority
        [source]*n,         # Source
        ["GOOSE"]*n,        # Type
        [flow_id]*n,        # Flow ID
        routes,             # Routes
        [new_state]*n,      # State
        sequences.tolist(), # Sequence
        timestamps.tolist() # Timestamps
    ))

    return source, packets


def _get_indexed_df(traffic_df):
    """
    Returns a version of the traffic DataFrame indexed by 'FLOW ID' for fast O(1) lookups.
    Uses a cache to avoid re-indexing the same DataFrame multiple times.

    Note: Uses id(traffic_df) as the cache key. If you mutate the DataFrame, clear _DF_INDEX_CACHE.
    """
    key = id(traffic_df)
    if key in _DF_INDEX_CACHE:
        return _DF_INDEX_CACHE[key]

    if isinstance(traffic_df, pd.DataFrame):
        # If already indexed by 'FLOW ID', return it.
        if getattr(traffic_df.index, "name", None) == "FLOW ID":
            _DF_INDEX_CACHE[key] = traffic_df
            return traffic_df
        # If the column exists, create and cache an indexed version.
        if "FLOW ID" in traffic_df.columns:
            indexed = traffic_df.set_index("FLOW ID", drop=False)
            _DF_INDEX_CACHE[key] = indexed
            return indexed

    # Fallback: return the original object (slower lookups).
    _DF_INDEX_CACHE[key] = traffic_df
    return traffic_df


def _merge_sorted_by_time(a, b):
    """Merge two lists sorted by packet arrival time (last element p[-1]). O(len(a)+len(b))."""
    i = j = 0
    merged = []
    la, lb = len(a), len(b)
    while i < la and j < lb:
        if a[i][-1] <= b[j][-1]:
            merged.append(a[i]); i += 1
        else:
            merged.append(b[j]); j += 1
    if i < la:
        merged.extend(a[i:])
    if j < lb:
        merged.extend(b[j:])
    return merged


def process_activated_flows(activated_flows, traffic_df, equipment, response_time,
                              source_flow_info, packets_dict, simulation_time):
    """
    Optimized version to process activated GOOSE flows.
      - Uses O(1) lookup on traffic_df if it's indexed.
      - Inserts new packets while maintaining sorted order without a full re-sort.
    """
    # Prepare df for fast (cached) lookups.
    df_lookup = _get_indexed_df(traffic_df)

    for flow_id in activated_flows:
        flow_row = None
        try:
            # Use .loc for O(1) lookup on the indexed DataFrame.
            # Use double brackets to ensure the result is a DataFrame.
            flow_row = df_lookup.loc[[flow_id]]
        except (KeyError, TypeError):
            # Fallback for non-indexed or non-DataFrame lookups.
            flow_row = traffic_df[traffic_df["FLOW ID"] == flow_id]
        
        if flow_row.empty:
            continue

        # Update the flow state.
        new_state = source_flow_info[equipment][flow_id][0] + 1
        source_flow_info[equipment][flow_id][0] = new_state

        # Build the new burst of packets.
        source, new_packets = build_goose_burst_packets(flow_row, response_time, new_state, simulation_time)
        if not new_packets:
            continue

        # Insert new packets efficiently while maintaining sort order by arrival time.
        if source not in packets_dict or not packets_dict[source]:
            packets_dict[source] = sorted(new_packets, key=lambda p: p[-1])
        else:
            existing_packets = packets_dict[source]
            if len(new_packets) == 1:
                # Insert a single packet using bisect to avoid a full re-sort.
                new_time = new_packets[0][-1]
                existing_times = [p[-1] for p in existing_packets]
                pos = bisect.bisect_right(existing_times, new_time)
                existing_packets.insert(pos, new_packets[0])
            else:
                # For multiple new packets, sort them and perform a linear merge.
                new_packets.sort(key=lambda p: p[-1])
                packets_dict[source] = _merge_sorted_by_time(existing_packets, new_packets)


def _filter_and_process_goose_burst(
    equipment,
    activated_flows,
    packets_dict,
    traffic_df,
    source_flow_info,
    response_time,
    current_time,
    simulation_time
):
    """
    Helper function to filter out old GOOSE packets and trigger the generation of a new burst.
    """
    if not activated_flows:
        return

    # Use a set for efficient O(1) membership checking.
    flows_to_process = set(activated_flows)

    # Filter out obsolete GOOSE packets from the source's queue.
    current_packets = packets_dict.get(equipment)
    if current_packets:
        packets_dict[equipment] = [
            p for p in current_packets
            if not (p[4] == "GOOSE" and p[5] in flows_to_process and p[-1] >= current_time)
        ]

    # Call the optimized function to generate and insert the new burst.
    process_activated_flows(flows_to_process, traffic_df, equipment, response_time, source_flow_info, packets_dict, simulation_time)


def process_goose_logic(
    equipment,
    arrived_packets,
    dest_flow_info,
    response_actions,
    pb_traffic_df,
    sb_traffic_df,
    pb_source_flow_info,
    sb_source_flow_info,
    pb_packets_dict,
    sb_packets_dict,
    current_time,
    equipment_processing_speed,
    simulation_time
):
    """Processes a received GOOSE packet and triggers corresponding response flows on PB and SB."""
    if not arrived_packets.get(equipment):
        return

    packet = arrived_packets[equipment][-1]

    # Only process GOOSE packets.
    if packet[4] != "GOOSE":
        return

    flow_id = packet[5]

    # Validate that the flow exists for this destination equipment.
    if flow_id not in dest_flow_info.get(equipment, {}):
        return

    # Check if the state has changed.
    current_state = dest_flow_info[equipment][flow_id][0]
    if packet[7] == current_state:
        return

    # Update the state for this destination.
    dest_flow_info[equipment][flow_id][0] = packet[7]

    # Check if this equipment and flow ID trigger any response actions.
    if equipment not in response_actions or flow_id not in response_actions[equipment]:
        return

    additional_delay, pb_activated_flows, sb_activated_flows = response_actions[equipment][flow_id]
    response_time = packet[0] / equipment_processing_speed + packet[-1] + additional_delay

    # Trigger response flows on the PB.
    _filter_and_process_goose_burst(
        equipment,
        pb_activated_flows,
        pb_packets_dict,
        pb_traffic_df,
        pb_source_flow_info,
        response_time,
        current_time,
        simulation_time,
    )
    # Trigger response flows on the SB.
    _filter_and_process_goose_burst(
        equipment,
        sb_activated_flows,
        sb_packets_dict,
        sb_traffic_df,
        sb_source_flow_info,
        response_time,
        current_time,
        simulation_time,
    )
    
    
def process_output_port_overflow(output_port_packets, lost_packets, port_buffer_size, buffer_sizes, output_port_queue_log, current_time):
    """Handles buffer overflow on output ports by dropping the newest, lowest-priority packets first."""
    for equipment, priority_queues in output_port_packets.items():
        while buffer_sizes[equipment] > port_buffer_size:
            # Find the newest packet among all priority queues to drop.
            packet_to_drop = None
            priority_of_packet = None
            max_time = -1

            for priority, queue in priority_queues.items():
                if not queue:
                    continue
                last_packet = queue[-1]
                if last_packet[-1] > max_time:
                    max_time = last_packet[-1]
                    packet_to_drop = last_packet
                    priority_of_packet = priority

            # Drop the identified packet.
            if packet_to_drop:
                priority_queues[priority_of_packet].pop()
                lost_packets[equipment].append(packet_to_drop)
                buffer_sizes[equipment] -= packet_to_drop[0]

                # Update output port queue log to reflect the drop
                new_row = output_port_queue_log[equipment][-1].copy()
                new_row[int(packet_to_drop[2]-1)] -= packet_to_drop[0] # Decrement priority size
                new_row[7] -= packet_to_drop[0] # Decrement total size
                new_row[-1] = current_time # Set timestamp of the drop
                output_port_queue_log[equipment].append(new_row)



def _update_packet_for_transmission(current_packet, equipment, equipment_info, link_free_time, output_throughput_log, arrival_type='Arr', route_log_str=None):
    """Calculates arrival time, delay, and returns the updated packet for transmission."""
    arrival_time = (current_packet[0] * 8) / (equipment_info[equipment][1] * 1e6)
    arrival_time += max(link_free_time[equipment][1], current_packet[-1])
    delay = arrival_time - current_packet[-1]

    # Log throughput data.
    throughput_row = [
        current_packet[0],
        int(current_packet[2]),
        max(link_free_time[equipment][1], current_packet[-1]),
        arrival_time
    ]
    output_throughput_log[equipment].append(throughput_row)

    link_free_time[equipment][1] = arrival_time

    # Manual copy is faster than deepcopy.
    new_packet = list(current_packet)
    new_packet[6] = current_packet[6].copy()
    if route_log_str:
        new_packet[6].append(route_log_str)
    else:
        new_packet[6].append(f'{arrival_type}_{equipment}')
    return arrival_time, delay, new_packet


def process_output_queues(output_port_packets,
                          link_free_time,
                          equipment_info,
                          output_throughput_log,
                          arrived_packets,
                          output_link_delays,
                          input_throughput_log,
                          input_link_delays,
                          input_port_packets,
                          input_port_queue_log,
                          output_port_queue_log,
                          switch_queue_log,
                          switch_names,
                          loop_dropped_packets,
                          current_time,
                          buffer_sizes):
    """
    Processes packets from output queues, respecting strict priority (7 down to 1).
    """
    for priority in range(7, 0, -1):
        for equipment, priority_queues in output_port_packets.items():
            queue = priority_queues[priority]
            if not queue:
                continue

            packet = queue[0]

            # Check if the packet is ready to be sent.
            if packet[-1] > current_time or link_free_time[equipment][1] > current_time:
                continue

            # Normal case (non-trunk link, final destination).
            if "TRUNK LINK" not in equipment:
                arrival_time, delay, new_packet = _update_packet_for_transmission(
                    packet, equipment, equipment_info, link_free_time, output_throughput_log,
                    route_log_str=f'Arr_{equipment}' # Final arrival, no switch involved
                )

                buffer_sizes[equipment] -= new_packet[0]
                arrived_packets[equipment].append(list(new_packet + [arrival_time]))

                # Update output port queue log.
                new_row = output_port_queue_log[equipment][-1].copy()
                new_row[int(new_packet[2]-1)] -= new_packet[0]
                new_row[7] -= new_packet[0]
                new_row[-1] = arrival_time
                output_port_queue_log[equipment].append(new_row)

                output_link_delays[equipment].append(delay)

            # Trunk link case (forward to another switch).
            else:
                match = re.search(r"TRUNK LINK (\d+)\.(\d+)", equipment)
                if match:
                    trunk_id, trunk_num = match.groups()
                    trunk_num = int(trunk_num)
                    other_trunk_num = 2 if trunk_num == 1 else 1
                    opposite_equipment = f"TRUNK LINK {trunk_id}.{other_trunk_num}"

                    if opposite_equipment in output_port_packets:
                        # Loop prevention check.
                        if f'PIn_{opposite_equipment}' not in packet[6]:
                            # Correctly calculate arrival time based on the *destination* trunk port's info.
                            # Note: The delay is calculated from the perspective of the *sending* port's link speed.
                            opposite_switch_id = equipment_info[opposite_equipment][2]
                            opposite_switch_name = switch_names[opposite_switch_id]
                            route_log_str = f"{opposite_switch_name}_PIn_{opposite_equipment}"

                            arrival_time, delay, new_packet = _update_packet_for_transmission(
                                packet, equipment, equipment_info, link_free_time,
                                output_throughput_log, arrival_type='PIn', route_log_str=route_log_str
                            )

                            buffer_sizes[equipment] -= new_packet[0]
                            # Add the packet to the correct priority queue on the destination trunk port.
                            packet_priority = new_packet[2]
                            
                            # Insert sorted by arrival time to avoid re-sorting later
                            new_packet_tuple = tuple(list(new_packet + [arrival_time]))
                            bisect.insort(input_port_packets[opposite_equipment][packet_priority], new_packet_tuple, key=lambda p: p[-1])
                            
                            # This function is not implemented yet.
                            # Log KPIs for the INPUT side of the destination trunk port.
                            input_throughput_log[opposite_equipment].append([
                                packet[0],
                                int(packet[2]),
                                max(link_free_time[equipment][1], packet[-1]),
                                arrival_time
                            ])
                            input_link_delays[opposite_equipment].append(delay)

                            # Update input port log of the destination trunk.
                            new_row_in = input_port_queue_log[opposite_equipment][-1].copy()
                            new_row_in[int(packet[2]-1)] += packet[0]
                            new_row_in[7] += packet[0]
                            new_row_in[-1] = arrival_time
                            input_port_queue_log[opposite_equipment].append(new_row_in)

                            # Update output port log of the source trunk.
                            new_row_out = output_port_queue_log[equipment][-1].copy()
                            new_row_out[int(new_packet[2]-1)] -= new_packet[0]
                            new_row_out[7] -= new_packet[0]
                            new_row_out[-1] = arrival_time
                            output_port_queue_log[equipment].append(new_row_out)

                            # Update switch log.
                            switch_name = switch_names[equipment_info[opposite_equipment][2]]
                            new_row_sw = switch_queue_log[switch_name][-1].copy()
                            new_row_sw[int(packet[2]-1)] += packet[0]
                            new_row_sw[7] += packet[0]
                            new_row_sw[-1] = arrival_time
                            switch_queue_log[switch_name].append(new_row_sw)

                            output_link_delays[equipment].append(delay)
                        else:
                            loop_dropped_packets[equipment].append(packet)

            # Remove the processed packet from the queue.
            del queue[0]
            

def process_input_queues(input_port_packets, lost_packets, port_buffer_size, equipment_info, switch_count, current_time, input_buffer_sizes, input_port_queue_log):
    """
    Optimized processing of packets in input queues.
    - Assumes queues are kept sorted by arrival time upon insertion.
    - Efficiently handles buffer overflow by dropping the newest, lowest-priority packet.
    - Classifies the highest-priority, earliest-arriving packet from each port for switch processing.
    
    Returns:
        list[list[tuple]]: A list of ready packets (equipment, arrival_time, priority), grouped by switch ID.
    """
    ready_packets_by_switch = [[] for _ in range(switch_count)]

    for equipment, priority_queues in input_port_packets.items():
        # --- Optimized Buffer Overflow Handling ---
        # Use the tracked buffer size instead of recalculating it.
        if input_buffer_sizes[equipment] > port_buffer_size:
            # Drop the newest packet from the lowest non-empty priority queue.
            # This is faster and fairer than searching all packets.
            for p_level in range(1, 8): # Iterate from lowest (1) to highest (7) priority
                queue_to_drop = priority_queues[p_level]
                if queue_to_drop:
                    # The newest packet is at the end of the sorted list.
                    packet_to_drop = queue_to_drop.pop() # Remove from queue
                    input_buffer_sizes[equipment] -= packet_to_drop[0] # Update buffer size
                    lost_packets[equipment].append(packet_to_drop)

                    # Update input port queue log to reflect the drop
                    new_row = input_port_queue_log[equipment][-1].copy()
                    new_row[int(packet_to_drop[2]-1)] -= packet_to_drop[0] # Decrement priority size
                    new_row[7] -= packet_to_drop[0] # Decrement total size
                    new_row[-1] = current_time # Set timestamp of the drop
                    input_port_queue_log[equipment].append(new_row)
                    # We only drop one packet per time step to re-evaluate.
                    break
        
        # --- Find the highest priority ready packet for this port ---
        # The queues are already sorted by arrival time, so no sort is needed here.
        for priority in range(7, 0, -1):
            queue = priority_queues[priority]
            if not queue:
                continue
            
            # The oldest packet is at the beginning of the sorted list.
            packet = queue[0]
            if packet[-1] <= current_time:
                switch_id = equipment_info[equipment][2]
                ready_packets_by_switch[switch_id].append(
                    (equipment, packet[-1], packet[2])
                )
                # Found the highest-priority ready packet for this port, so we can stop searching.
                break

    return ready_packets_by_switch


def _get_vlan_destinations(source_equipment, vlan_id, equipment_info, switch_id, vlan_table):
    """
    Determines the destination equipment for a packet based on its VLAN and switch.
    If the VLAN is not found, it returns all other equipment on the same switch.
    """
    if vlan_table is not None and vlan_id in vlan_table["VLAN ID"].values: # VLAN ID is standard
        vlan_row = vlan_table[vlan_table["VLAN ID"] == vlan_id]
        # Ensure the value is treated as a string before splitting.
        ports_value = str(vlan_row["PORTS"].values[0])
        # Split the string by the semicolon separator.
        vlan_ports = set(map(str.strip, ports_value.split(";")))
        return [
            eq for eq, (port, _, eq_sw_id) in equipment_info.items()
            if str(port) in vlan_ports and eq_sw_id == switch_id and eq != source_equipment
        ]
    else:
        # Broadcast to all other ports on the switch if VLAN is not defined.
        return [
            eq for eq, (_, _, eq_sw_id) in equipment_info.items()
            if eq_sw_id == switch_id and eq != source_equipment
        ]


def process_switch_forwarding(ready_packets_by_switch, input_port_packets, output_port_packets,
                              input_port_queue_log, output_port_queue_log, switch_queue_log,
                              switch_processing_log, switch_free_time, equipment_info,
                              switch_names, vlan_tables, current_time, switch_processing_speed,
                              buffer_sizes, input_buffer_sizes):
    """
    Processes packet forwarding within each switch.
    - Selects the highest-priority, earliest-arriving packet.
    - Determines destinations based on VLAN or broadcasts within the switch.
    - Forwards the packet to the appropriate output queues and updates metrics.
    """
    for switch_id, ready_packets in enumerate(ready_packets_by_switch):
        if not ready_packets:
            continue

        # Select the packet with the highest priority and earliest time.
        max_priority = max(ready_packets, key=lambda p: p[2])[2]
        candidates = [p for p in ready_packets if p[2] == max_priority]
        source_equipment, _, _ = min(candidates, key=lambda p: p[1])

        if current_time < switch_free_time[switch_id]:
            continue

        # Get the packet from the correct priority queue.
        # The queue is already sorted by time, so we take the first element.
        packet = input_port_packets[source_equipment][max_priority][0]

        output_port_arrival = (packet[0] * 8) / switch_processing_speed + max(switch_free_time[switch_id], packet[-1])
        switch_free_time[switch_id] = output_port_arrival

        switch_name = switch_names[equipment_info[source_equipment][2]]
        vlan_id = packet[1]
        vlan_table = vlan_tables.get(switch_name, None)

        # Determine destinations and forward the packet.
        destination_equipments = _get_vlan_destinations(source_equipment, vlan_id, equipment_info, switch_id, vlan_table)
        for dest_equipment in destination_equipments:
            # Use a faster manual copy instead of deepcopy for performance.
            switch_name_for_log = switch_names[switch_id]
            new_packet = list(packet)
            new_packet[6] = packet[6].copy()
            new_packet[6].append(f'{switch_name_for_log}_POut_{dest_equipment}')
            packet_priority = new_packet[2] # This is the same as packet[2]
            buffer_sizes[dest_equipment] += new_packet[0]
            output_port_packets[dest_equipment][packet_priority].append(tuple(list(new_packet) + [output_port_arrival]))
            
            
            # Update output port queue log.
            new_row = output_port_queue_log[dest_equipment][-1].copy()
            new_row[int(new_packet[2]-1)] += new_packet[0]
            new_row[7] += new_packet[0]
            new_row[-1] = output_port_arrival
            output_port_queue_log[dest_equipment].append(new_row)

        # Update logs for the source port and the switch.
        for log_dict in [input_port_queue_log, switch_queue_log]:
            if log_dict is input_port_queue_log:
                key = source_equipment
            else:
                key = switch_names[equipment_info[source_equipment][2]]
        
            new_row = log_dict[key][-1].copy()
            new_row[int(packet[2]-1)] -= packet[0]
            new_row[7] -= packet[0]
            new_row[-1] = output_port_arrival
            log_dict[key].append(new_row)
        
        # Log switch processing time.
        new_proc_row = switch_processing_log[switch_name][-1].copy()
        new_proc_row[0] = (packet[0] * 8) / switch_processing_speed
        new_proc_row[-1] = max(switch_free_time[switch_id], packet[-1])
        switch_processing_log[switch_name].append(new_proc_row)
        
        # Remove the processed packet from the input port queue and update the buffer size.
        processed_packet = input_port_packets[source_equipment][packet[2]].pop(0)
        input_buffer_sizes[source_equipment] -= processed_packet[0]


def process_equipment_to_port(equipment_packets, link_free_time, equipment_info, switch_names, 
                              input_throughput_log, input_port_packets,
                              input_port_queue_log, switch_queue_log, input_link_delays,
                              current_time, input_buffer_sizes):
    """
    Processes packets moving from their source equipment to the switch's input port.
    """
    for equipment in equipment_packets:
        if (equipment_packets[equipment] and 
            equipment_packets[equipment][0][-1] <= current_time and 
            link_free_time[equipment][0] <= current_time):

            packet = equipment_packets[equipment][0]

            # Calculate arrival time and delay.
            input_port_arrival = (packet[0] * 8) / (equipment_info[equipment][1] * 1e6) + \
                                     max(link_free_time[equipment][0], packet[-1])
            added_delay = input_port_arrival - packet[-1]

            # Log input link throughput.
            throughput_row = [
                packet[0],
                int(packet[2]),
                max(link_free_time[equipment][0], packet[-1]),
                input_port_arrival
            ]
            input_throughput_log[equipment].append(throughput_row)

            # Update link free time.
            link_free_time[equipment][0] = input_port_arrival

            # Move packet to the input port queue.
            # Use a faster manual copy instead of deepcopy.
            switch_name_for_log = switch_names[equipment_info[equipment][2]]
            new_packet = list(packet)
            new_packet[6] = packet[6].copy()
            new_packet[6].append(f"{switch_name_for_log}_PIn_{equipment}")
            packet_priority = new_packet[2]

            # Insert sorted by arrival time to avoid re-sorting later
            new_packet_tuple = tuple(new_packet + [input_port_arrival])
            bisect.insort(input_port_packets[equipment][packet_priority], new_packet_tuple, key=lambda p: p[-1])
            input_buffer_sizes[equipment] += packet[0] # Update buffer size

            # Update input port queue log.
            new_row_port = input_port_queue_log[equipment][-1].copy()
            new_row_port[int(packet[2] - 1)] += packet[0]
            new_row_port[7] += packet[0]
            new_row_port[-1] = input_port_arrival
            input_port_queue_log[equipment].append(new_row_port)

            # Update switch queue log.
            switch_name = switch_names[equipment_info[equipment][2]]
            new_row_sw = switch_queue_log[switch_name][-1].copy()
            new_row_sw[int(packet[2] - 1)] += packet[0]
            new_row_sw[7] += packet[0]
            new_row_sw[-1] = input_port_arrival
            switch_queue_log[switch_name].append(new_row_sw)

            # Store delay.
            input_link_delays[equipment].append(added_delay)

            # Remove processed packet.
            equipment_packets[equipment].pop(0)


def process_faults(faults_df, delta_t, current_time, simulation_time,
                   pb_packets_dict, pb_traffic_df, pb_source_flow_info,
                   sb_packets_dict, sb_traffic_df, sb_source_flow_info,
                   fault_pointer=0):
    """
    Processes GOOSE flow faults and generates corresponding burst packets.
    Uses an incremental pointer for efficiency. `faults_df` must be pre-sorted by time.
    """
    if faults_df is None or faults_df.empty:
        return faults_df, fault_pointer

    timestamps = faults_df["TIME (seconds)"].to_numpy()
    n = len(timestamps)

    # Advance the pointer to find faults within the current time window.
    limit = current_time - 2 * delta_t
    start_pos = fault_pointer
    while fault_pointer < n and timestamps[fault_pointer] < limit:
        fault_pointer += 1

    # Process the faults found in this step.
    if fault_pointer > start_pos:
        faults_to_process = faults_df.iloc[start_pos:fault_pointer]

        for _, row in faults_to_process.iterrows():
            faulty_equipment = row["EQUIPMENT"]
            fault_time = row["TIME (seconds)"]
            faulty_flow_id = row["FLOW ID"]
            faulty_bus = row["BUS"] # BUS is standard

            # Select data structures based on the bus (PB or SB).
            if faulty_bus == "PB":
                packets_dict = pb_packets_dict
                traffic_df = pb_traffic_df
                flow_info = pb_source_flow_info
            else:  # SB
                packets_dict = sb_packets_dict
                traffic_df = sb_traffic_df
                flow_info = sb_source_flow_info

            # Clear obsolete GOOSE packets from the source queue.
            packets_dict[faulty_equipment] = [
                p for p in packets_dict[faulty_equipment]
                if not (p[4] == "GOOSE" and p[5] == faulty_flow_id and p[-1] >= current_time)
            ]

            # Get flow data.
            flow_row = traffic_df[traffic_df["FLOW ID"] == faulty_flow_id]
            if flow_row.empty:
                continue

            # Update state and build new packets.
            new_state = flow_info[faulty_equipment][faulty_flow_id][0] + 1
            flow_info[faulty_equipment][faulty_flow_id][0] = new_state

            source, new_packets = build_goose_burst_packets(flow_row, fault_time, new_state, simulation_time)
            if not new_packets:
                continue

            # Insert new packets and re-sort.
            packets_dict[source].extend(new_packets)
            packets_dict[source].sort(key=lambda p: p[-1])

    return faults_df, fault_pointer