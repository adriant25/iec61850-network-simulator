# ui_components.py

from PyQt5.QtWidgets import (QDialog, QVBoxLayout, QTreeWidget, QTreeWidgetItem, 
                             QPushButton, QGroupBox, QHBoxLayout, QCheckBox,
                             QApplication, QHeaderView)
from collections import defaultdict
import re

class PlotSelectionDialog(QDialog):
    """
    A dialog window that allows the user to select specific links and metrics
    for generating detailed plots.
    """
    def __init__(self, pb_equipment_info, sb_equipment_info, pb_switch_names, sb_switch_names, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Select Plots to Generate")
        self.setMinimumSize(600, 500)

        # Store data needed to build the tree
        self.pb_equipment_info = pb_equipment_info
        self.sb_equipment_info = sb_equipment_info
        self.pb_switch_names = pb_switch_names
        self.sb_switch_names = sb_switch_names

        # Main layout
        layout = QVBoxLayout(self)

        # --- Tree Widget for Link Selection ---
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["Network Element", "Type"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        layout.addWidget(self.tree)

        # --- Select All Checkbox ---
        self.select_all_checkbox = QCheckBox("Select/Deselect All Links")
        layout.addWidget(self.select_all_checkbox)
        self.select_all_checkbox.stateChanged.connect(self.toggle_all_links)
        self._populate_tree()

        # --- Checkboxes for Metric Selection ---
        metrics_group = QGroupBox("Select Metrics to Plot")
        metrics_layout = QHBoxLayout()
        self.check_queue = QCheckBox("Queue Size")
        self.check_throughput = QCheckBox("Throughput")
        
        self.check_queue.setChecked(True)
        self.check_throughput.setChecked(True)

        metrics_layout.addWidget(self.check_queue)
        metrics_layout.addWidget(self.check_throughput)
        metrics_group.setLayout(metrics_layout)
        layout.addWidget(metrics_group)

        # --- Action Buttons ---
        buttons_layout = QHBoxLayout()
        self.plot_button = QPushButton("Generate Plots")
        self.cancel_button = QPushButton("Cancel")
        buttons_layout.addStretch()
        buttons_layout.addWidget(self.cancel_button)
        buttons_layout.addWidget(self.plot_button)
        layout.addLayout(buttons_layout)

        # --- Connections ---
        self.plot_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)

    def _populate_tree(self):
        """Fills the tree widget with switches and their connected equipment."""
        # Group equipment by switch
        pb_links_by_switch = self._group_by_switch(self.pb_equipment_info, self.pb_switch_names)
        sb_links_by_switch = self._group_by_switch(self.sb_equipment_info, self.sb_switch_names)

        # Create top-level items for PB and SB
        pb_root = QTreeWidgetItem(self.tree, ["Process Bus (PB)"])
        sb_root = QTreeWidgetItem(self.tree, ["Station Bus (SB)"])

        self._add_children_to_root(pb_root, pb_links_by_switch)
        self._add_children_to_root(sb_root, sb_links_by_switch)

        self.tree.expandAll()

    def _group_by_switch(self, equipment_info, switch_names):
        """Helper to group equipment by the switch they are connected to."""
        grouped = defaultdict(list)
        for eq_name, (_, _, switch_idx) in equipment_info.items():
            switch_name = switch_names[switch_idx]
            grouped[switch_name].append(eq_name)
        return grouped

    def _add_children_to_root(self, root_item, links_by_switch):
        """Adds switch and equipment items to a root tree item (PB or SB)."""
        # Determine the bus suffix based on the root item's text
        bus_suffix = "_PB" if "Process Bus" in root_item.text(0) else "_SB"

        for switch_name, equipment_list in sorted(links_by_switch.items()):
            # Display switch name with suffix
            switch_item = QTreeWidgetItem(root_item, [f"{switch_name}{bus_suffix}", "Switch"])
            for eq_name in sorted(equipment_list):
                # For equipment, append the bus suffix to the name displayed and stored
                suffixed_eq_name = f"{eq_name}{bus_suffix}"
                eq_type = "Trunk Link" if "TRUNK LINK" in eq_name else "End Device"
                child_item = QTreeWidgetItem(switch_item, [suffixed_eq_name, eq_type])
                child_item.setCheckState(0, 0) # Add a checkbox

    def toggle_all_links(self, state):
        """Checks or unchecks all equipment items in the tree."""
        root = self.tree.invisibleRootItem()
        for i in range(root.childCount()): # Iterate PB/SB
            bus_root = root.child(i)
            for j in range(bus_root.childCount()): # Iterate Switches
                switch_item = bus_root.child(j)
                for k in range(switch_item.childCount()): # Iterate Equipment
                    eq_item = switch_item.child(k)
                    eq_item.setCheckState(0, state) # state is 2 for checked, 0 for unchecked

    def get_selection(self):
        """
        Retrieves the selected links and metrics from the dialog.
        Returns a tuple: (selected_links, selected_metrics)
        """
        selected_links = []
        root = self.tree.invisibleRootItem()
        for i in range(root.childCount()): # Iterate PB/SB
            bus_root = root.child(i)
            for j in range(bus_root.childCount()): # Iterate Switches
                switch_item = bus_root.child(j)
                for k in range(switch_item.childCount()): # Iterate Equipment
                    eq_item = switch_item.child(k)
                    if eq_item.checkState(0) == 2: # 2 means checked
                        selected_links.append(eq_item.text(0))
        
        selected_metrics = {
            'queue': self.check_queue.isChecked(),
            'throughput': self.check_throughput.isChecked()
        }
        return selected_links, selected_metrics

    @staticmethod
    def run_dialog(pb_equipment_info, sb_equipment_info, pb_switch_names, sb_switch_names):
        """Static method to create, run, and return the selection."""
        # Ensure a QApplication instance exists
        app = QApplication.instance()
        if app is None:
            app = QApplication([])
            
        dialog = PlotSelectionDialog(pb_equipment_info, sb_equipment_info, pb_switch_names, sb_switch_names)
        if dialog.exec_() == QDialog.Accepted:
            return dialog.get_selection()
        return None, None

class FlowPlotSelectionDialog(QDialog):
    """
    A dialog window for selecting specific traffic flows to plot, organized by
    bus, equipment, and traffic type.
    """
    def __init__(self, pb_arrived_packets, sb_arrived_packets, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Select Flows for Delay Plotting")
        self.setMinimumSize(600, 500)

        layout = QVBoxLayout(self)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["Network Element", "ID"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        layout.addWidget(self.tree)

        # --- Select All Checkbox ---
        self.select_all_checkbox = QCheckBox("Select/Deselect All Flows")
        layout.addWidget(self.select_all_checkbox)
        self.select_all_checkbox.stateChanged.connect(self.toggle_all_flows)

        self._populate_tree(pb_arrived_packets, sb_arrived_packets)

        # --- Checkboxes for Metric Selection ---
        metrics_group = QGroupBox("Select Metrics to Plot for Selected Flows")
        metrics_layout = QHBoxLayout()
        self.check_delay = QCheckBox("Delay")
        self.check_jitter = QCheckBox("Jitter")
        self.check_loss = QCheckBox("Packet Loss")
        
        self.check_delay.setChecked(True)
        self.check_jitter.setChecked(True)
        self.check_loss.setChecked(True)

        metrics_layout.addWidget(self.check_delay)
        metrics_layout.addWidget(self.check_jitter)
        metrics_layout.addWidget(self.check_loss)
        metrics_group.setLayout(metrics_layout)
        layout.addWidget(metrics_group)

        # --- Action Buttons ---
        buttons_layout = QHBoxLayout()
        self.plot_button = QPushButton("Generate Plots")
        self.cancel_button = QPushButton("Cancel")
        buttons_layout.addStretch()
        buttons_layout.addWidget(self.cancel_button)
        buttons_layout.addWidget(self.plot_button)
        layout.addLayout(buttons_layout)

        self.plot_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)

    def _populate_tree(self, pb_arrived, sb_arrived):
        """Fills the tree with flows grouped by bus, source, and type."""
        pb_root = QTreeWidgetItem(self.tree, ["Process Bus (PB)"])
        sb_root = QTreeWidgetItem(self.tree, ["Station Bus (SB)"])

        self._add_flows_to_root(pb_root, pb_arrived, "_PB")
        self._add_flows_to_root(sb_root, sb_arrived, "_SB")

    def _add_flows_to_root(self, root_item, arrived_packets, bus_suffix):
        """Helper to parse arrived packets and build the tree structure."""
        # {source_eq: {traffic_type: {flow_id: {dest_eq, ...}}}}
        flows_by_source_dest = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))

        for dest_eq, packets in arrived_packets.items():
            for packet in packets:
                source = packet[3] # Source is at index 3
                traffic_type = packet[4]
                flow_id = packet[5]
                
                # For PTP, use the full type name as the "flow"
                if "PTP" in traffic_type:
                    flows_by_source_dest[source][traffic_type][traffic_type].add(dest_eq)
                else:
                    flows_by_source_dest[source][traffic_type][flow_id].add(dest_eq)

        # Now build the tree from the structured data
        for source_eq, types in sorted(flows_by_source_dest.items()):
            suffixed_source_name = f"{source_eq}{bus_suffix}"
            source_item = QTreeWidgetItem(root_item, [suffixed_source_name, "Source Equipment"])
            
            for traffic_type, flows in sorted(types.items()):
                type_item = QTreeWidgetItem(source_item, [traffic_type])
                
                for flow_id, dests in sorted(flows.items()):
                    # For PTP, flow_id is the message type. For others, it's an int.
                    flow_item = QTreeWidgetItem(type_item, [str(flow_id)])

                    dest_set = dests # Use the actual destinations for all flow types

                    for dest_eq in sorted(dest_set):
                        unique_id = f"{suffixed_source_name}|{traffic_type}|{str(flow_id)}|{dest_eq}"
                        dest_item = QTreeWidgetItem(flow_item, [dest_eq, "Destination"])
                        dest_item.setData(0, 10, unique_id) # Store unique ID in a custom role
                        dest_item.setCheckState(0, 0)

    def toggle_all_flows(self, state):
        """Checks or unchecks all destination items in the tree."""
        root = self.tree.invisibleRootItem()
        for i in range(root.childCount()):  # Level: PB/SB
            bus_root = root.child(i)
            for j in range(bus_root.childCount()):  # Level: Source Equipment
                source_item = bus_root.child(j)
                for k in range(source_item.childCount()):  # Level: Traffic Type
                    type_item = source_item.child(k)
                    for l in range(type_item.childCount()):  # Level: Flow ID
                        flow_item = type_item.child(l)
                        for m in range(flow_item.childCount()):  # Level: Destination
                            dest_item = flow_item.child(m)
                            dest_item.setCheckState(0, state)

    def get_selection(self):
        """
        Retrieves the unique identifiers of the selected flows and the selected metrics.
        Returns a tuple: (selected_flows, selected_metrics)
        """
        selected_flows = []
        root = self.tree.invisibleRootItem()
        for i in range(root.childCount()):  # Level: PB/SB
            bus_root = root.child(i)
            for j in range(bus_root.childCount()):  # Level: Source Equipment
                source_item = bus_root.child(j)
                for k in range(source_item.childCount()):  # Level: Traffic Type
                    type_item = source_item.child(k)
                    for l in range(type_item.childCount()):  # Level: Flow ID
                        flow_item = type_item.child(l)
                        for m in range(flow_item.childCount()):  # Level: Destination
                            dest_item = flow_item.child(m)
                            
                            # If the destination item is checked
                            if dest_item.checkState(0) == 2:  # 2 corresponds to Qt.Checked
                                
                                # --- START OF MODIFICATION ---

                                # 1. Get the text from each level of the tree.
                                # We use .text(0) to get the visible string in column 0.
                                bus_text = bus_root.text(0)          # E.g., "PB"
                                source_text = source_item.text(0)    # E.g., "EquipmentA"
                                type_text = type_item.text(0)        # E.g., "GOOSE"
                                flow_id_text = flow_item.text(0)     # E.g., "101"
                                dest_text = dest_item.text(0)        # E.g., "EquipmentB"

                                # 2. Build the string with the format expected by the other function.
                                # The required format is: Bus|Source|TrafficType|FlowID|Destination
                                
                                # For PTP, the type_text is the full message name (e.g., "PTP Announce Message")
                                # and the flow_id_text is the same. We will use a generic "PTP" for the type
                                # and the full message name for the ID to avoid duplication.
                                if "PTP" in type_text:
                                    full_flow_id = f"{bus_text}|{source_text}|PTP|{type_text}|{dest_text}"
                                else:
                                    full_flow_id = f"{bus_text}|{source_text}|{type_text}|{flow_id_text}|{dest_text}"

                                # 3. Append the correctly formatted string to the list
                                selected_flows.append(full_flow_id)

                                # --- END OF MODIFICATION ---

        selected_metrics = {
            'delay': self.check_delay.isChecked(),
            'jitter': self.check_jitter.isChecked(),
            'loss': self.check_loss.isChecked()
        }
        return selected_flows, selected_metrics

    @staticmethod
    def run_dialog(pb_arrived_packets, sb_arrived_packets):
        app = QApplication.instance() or QApplication([])
        dialog = FlowPlotSelectionDialog(pb_arrived_packets, sb_arrived_packets)
        if dialog.exec_() == QDialog.Accepted:
            return dialog.get_selection()
        return [], {}