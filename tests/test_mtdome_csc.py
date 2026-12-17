# This file is part of ts_mtdome.
#
# Developed for the Vera C. Rubin Observatory Telescope and Site Systems.
# This product includes software developed by the LSST Project
# (https://www.lsst.org).
# See the COPYRIGHT file at the top-level directory of this distribution
# for details of code ownership.
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.

import asyncio
import contextlib
import logging
import math
import pathlib
import typing
import unittest
from unittest.mock import patch

import numpy as np
import pytest
import yaml

from lsst.ts import mtdome, mtdomecom, salobj, tcpip, utils
from lsst.ts.xml import sal_enums
from lsst.ts.xml.component_info import ComponentInfo
from lsst.ts.xml.enums.MTDome import (
    Brake,
    EnabledState,
    Louver,
    MotionState,
    OnOff,
    OpenClose,
    OperationalMode,
    PowerManagementMode,
    SubSystemId,
)

STD_TIMEOUT = 10  # standard command and event timeout (sec)
SHORT_TIMEOUT = 1  # short command and event timeout (sec)

CONFIG_DIR = pathlib.Path(__file__).parent / "data" / "config"

# TODO SSW-3357 Remove backward compatibility.
ci = ComponentInfo(name="MTDome", topic_subname="")


class CscTestCase(salobj.BaseCscTestCase, unittest.IsolatedAsyncioTestCase):
    _randomize_topic_subname = True

    def basic_make_csc(
        self,
        initial_state: salobj.State,
        config_dir: str,
        simulation_mode: int,
        override: str = "",
        **kwargs: typing.Dict,
    ) -> None:
        # Disable all periodic tasks so the unit tests can take full control.
        return mtdome.MTDomeCsc(
            initial_state=initial_state,
            config_dir=config_dir,
            simulation_mode=simulation_mode,
            override=override,
            start_periodic_tasks=False,
        )

    @contextlib.asynccontextmanager
    async def create_mock_controller(
        self,
        port: int,
        include_command_id: bool = True,
    ) -> typing.AsyncGenerator[tcpip.BaseClientOrServer, None]:
        mock_ctrl = mtdomecom.MockMTDomeController(
            port=port,
            log=logging.getLogger("CscTestCase"),
        )
        mock_ctrl.determine_current_tai = self.determine_current_tai
        await asyncio.wait_for(mock_ctrl.start_task, timeout=STD_TIMEOUT)
        yield mock_ctrl
        await mock_ctrl.close()

    async def test_standard_state_transitions(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            enabled_commands = (
                mtdomecom.CommandName.MOVE_AZ,
                mtdomecom.CommandName.MOVE_EL,
                mtdomecom.CommandName.STOP_AZ,
                mtdomecom.CommandName.STOP_EL,
                "stop",
                mtdomecom.CommandName.CRAWL_AZ,
                mtdomecom.CommandName.CRAWL_EL,
                mtdomecom.CommandName.SET_LOUVERS,
                mtdomecom.CommandName.CLOSE_LOUVERS,
                mtdomecom.CommandName.STOP_LOUVERS,
                mtdomecom.CommandName.OPEN_SHUTTER,
                mtdomecom.CommandName.CLOSE_SHUTTER,
                mtdomecom.CommandName.STOP_SHUTTER,
                mtdomecom.CommandName.SET_PHOTOCELL_SHUTTER,
                mtdomecom.CommandName.PARK,
                "goStationary",
                mtdomecom.CommandName.GO_STATIONARY_AZ,
                mtdomecom.CommandName.GO_STATIONARY_EL,
                mtdomecom.CommandName.GO_STATIONARY_LOUVERS,
                mtdomecom.CommandName.GO_STATIONARY_SHUTTER,
                mtdomecom.CommandName.SET_TEMPERATURE,
                mtdomecom.CommandName.FANS,
                mtdomecom.CommandName.INFLATE,
                mtdomecom.CommandName.EXIT_FAULT,
                mtdomecom.CommandName.HOME,
                mtdomecom.CommandName.SET_ZERO_AZ,
                mtdomecom.CommandName.CALIBRATE_EL,
                mtdomecom.CommandName.RESET_DRIVES_AZ,
                mtdomecom.CommandName.RESET_DRIVES_EL,
                mtdomecom.CommandName.RESET_DRIVES_LOUVERS,
                mtdomecom.CommandName.RESET_DRIVES_SHUTTER,
                "setOperationalMode",
                mtdomecom.CommandName.SET_POWER_MANAGEMENT_MODE,
            )

            # TODO SSW-3357 Remove backward compatibility and add these two
            #  values to the tuple above.
            if "cmd_parkLouvers" in ci.topics:
                enabled_commands = (  # type: ignore
                    *enabled_commands,
                    mtdomecom.CommandName.PARK_LOUVERS,
                    mtdomecom.CommandName.UNPARK_LOUVERS,
                )

            await self.check_standard_state_transitions(enabled_commands=enabled_commands)

    async def test_version(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.assert_next_sample(
                self.remote.evt_softwareVersions,
                cscVersion=mtdome.__version__,
                subsystemVersions="",
            )

    async def determine_current_tai(self) -> None:
        # Deliberately left empty.
        pass

    async def set_csc_to_enabled(self, set_mock_determine_time: bool = True) -> None:
        await salobj.set_summary_state(remote=self.remote, state=salobj.State.ENABLED)
        await self.assert_next_sample(topic=self.remote.evt_azEnabled, state=EnabledState.ENABLED)
        await self.assert_next_sample(topic=self.remote.evt_elEnabled, state=EnabledState.ENABLED)
        await self.assert_next_sample(topic=self.remote.evt_shutterEnabled, state=EnabledState.ENABLED)
        await self.assert_next_sample(topic=self.remote.evt_louversEnabled, state=EnabledState.ENABLED)
        await self.assert_next_sample(topic=self.remote.evt_brakesEngaged, brakes="0")

        for evt_name in mtdomecom.MONCS_EVENT_NAMES.keys():
            evt = getattr(self.remote, f"evt_{evt_name}")
            await self.assert_next_sample(topic=evt)

        if set_mock_determine_time:
            self.csc.mtdome_com.mock_ctrl.determine_current_tai = self.determine_current_tai

        sub_system_ids = (
            SubSystemId.AMCS
            | SubSystemId.LWSCS
            | SubSystemId.APSCS
            | SubSystemId.LCS
            | SubSystemId.THCS
            | SubSystemId.RAD
            | SubSystemId.CSCS
            | SubSystemId.CBCS
        )
        await self.validate_operational_mode(
            operational_mode=OperationalMode.NORMAL, sub_system_ids=sub_system_ids
        )
        await self.assert_next_sample(topic=self.remote.evt_azConfigurationApplied)

    async def assert_command_replied(self, cmd: str) -> None:
        """Assert that the specified command has been replied to.

        The `commands_without_reply` dict contains (commandId, command) pairs
        for which a command has been sent but hasn't been replied to yet. Call
        this method after receiving a reply to ensure that the (commandId,
        command) pair has been removed from the dict, indicating that it has
        been replied to with the correct commandId.

        In general, it is unwise to use this method with any of the status
        commands, since the CSC sends those in a loop and at any given time
        such a command is likely to have been issued by that loop.

        Parameters
        ----------
        cmd : `str`
            The command that should have been replied to.
        """
        assert (
            len(
                [
                    key
                    for key in self.csc.mtdome_com.commands_without_reply
                    if self.csc.mtdome_com.commands_without_reply[key].command == cmd
                ]
            )
            == 0
        )

    async def test_do_moveAz(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            # Set the TAI time in the mock controller for easier control
            self.csc.mtdome_com.mock_ctrl.current_tai = utils.current_tai()
            self.csc.mtdome_com.mock_ctrl.amcs.current_state = MotionState.MOVING.name

            await self.assert_next_sample(
                topic=self.remote.evt_azMotion,
                state=MotionState.PARKED,
                inPosition=True,
            )

            desired_position = 40
            desired_velocity = 0.1
            await self.remote.cmd_moveAz.set_start(
                position=desired_position,
                velocity=desired_velocity,
                timeout=STD_TIMEOUT,
            )
            data = await self.assert_next_sample(topic=self.remote.evt_azTarget, position=desired_position)
            await self.assert_command_replied(cmd=mtdomecom.CommandName.MOVE_AZ)
            assert math.isclose(desired_velocity, data.velocity, abs_tol=1e-7)

            # Give some time to the mock device to move.
            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1

            # Now also check the azMotion event.
            await self.csc.mtdome_com.status_amcs()
            amcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.AMCS.value]
            assert amcs_status["status"]["status"] == MotionState.MOVING.name
            await self.assert_next_sample(
                topic=self.remote.evt_azMotion,
                state=MotionState.MOVING,
                inPosition=False,
            )

    async def test_do_moveAz_to_same_position(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()
            self.csc.mtdome_com.reject_small_azimuth_motions = True

            # Set the TAI time in the mock controller for easier control
            self.csc.mtdome_com.mock_ctrl.current_tai = utils.current_tai()

            desired_position = 40
            desired_velocity = 0.0
            await self.remote.cmd_moveAz.set_start(
                position=desired_position,
                velocity=desired_velocity,
                timeout=STD_TIMEOUT,
            )
            data = await self.assert_next_sample(topic=self.remote.evt_azTarget, position=desired_position)
            await self.assert_command_replied(cmd=mtdomecom.CommandName.MOVE_AZ)
            assert math.isclose(desired_velocity, data.velocity, abs_tol=1e-7)

            # Repeat the command, which should fail.
            with pytest.raises(salobj.AckError):
                await self.remote.cmd_moveAz.set_start(
                    position=desired_position,
                    velocity=desired_velocity,
                    timeout=STD_TIMEOUT,
                )

            # Now disable rejection and the command should not raise an
            # exception.
            self.csc.mtdome_com.reject_small_azimuth_motions = False
            await self.remote.cmd_moveAz.set_start(
                position=desired_position,
                velocity=desired_velocity,
                timeout=STD_TIMEOUT,
            )

    async def test_do_moveEl(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            # Set the TAI time in the mock controller for easier control
            self.csc.mtdome_com.mock_ctrl.current_tai = utils.current_tai()
            # Set the mock device status TAI time to the mock controller time
            # for easier control
            self.csc.mtdome_com.mock_ctrl.lwscs.command_time_tai = self.csc.mtdome_com.mock_ctrl.current_tai
            # Set LWSCS state to skip most of the startup states.
            self.csc.mtdome_com.mock_ctrl.lwscs.current_state = MotionState.MOVING.name

            await self.assert_next_sample(
                topic=self.remote.evt_elMotion,
                state=MotionState.STOPPED_BRAKED,
                inPosition=True,
            )

            desired_position = 40
            await self.remote.cmd_moveEl.set_start(position=desired_position, timeout=STD_TIMEOUT)
            await self.assert_next_sample(
                topic=self.remote.evt_elTarget, position=desired_position, velocity=0
            )
            await self.assert_command_replied(cmd=mtdomecom.CommandName.MOVE_EL)

            # Now also check the elMotion event.
            await self.csc.mtdome_com.status_lwscs()
            amcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.LWSCS.value]
            assert amcs_status["status"]["status"] == MotionState.MOVING.name
            await self.assert_next_sample(
                topic=self.remote.evt_elMotion,
                state=MotionState.MOVING,
                inPosition=False,
            )

    async def test_do_stopAz(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            # Set the TAI time in the mock controller for easier control
            self.csc.mtdome_com.mock_ctrl.current_tai = utils.current_tai()

            await self.csc.mtdome_com.status_amcs()
            await self.assert_next_sample(
                topic=self.remote.evt_azMotion,
                state=MotionState.PARKED,
                inPosition=True,
            )

            # First the AMCS needs to be moving before it can be stopped.
            desired_position = 40
            desired_velocity = 0.1
            await self.remote.cmd_moveAz.set_start(
                position=desired_position,
                velocity=desired_velocity,
                timeout=STD_TIMEOUT,
            )

            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1
            self.csc.mtdome_com.mock_ctrl.amcs.current_state = MotionState.MOVING.name

            await self.csc.mtdome_com.status_amcs()
            await self.assert_next_sample(
                topic=self.remote.evt_azMotion,
                state=MotionState.MOVING,
                inPosition=False,
            )
            await self.assert_command_replied(cmd=mtdomecom.CommandName.MOVE_AZ)

            await self.remote.cmd_stop.set_start(engageBrakes=False, subSystemIds=SubSystemId.AMCS)

            await self.csc.mtdome_com.status_amcs()
            await self.assert_next_sample(
                topic=self.remote.evt_azMotion,
                state=MotionState.STOPPED,
                inPosition=True,
            )
            await self.assert_command_replied(cmd="stop")

    async def test_do_stopEl(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()
            await self.remote.cmd_stop.set_start(engageBrakes=False, subSystemIds=SubSystemId.LWSCS)

            # First the AMCS needs to be moving before it can be stopped.
            desired_position = 40
            await self.remote.cmd_moveEl.set_start(
                position=desired_position,
                timeout=STD_TIMEOUT,
            )

            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1

            await self.assert_next_sample(
                topic=self.remote.evt_elMotion,
                state=MotionState.STOPPED_BRAKED,
                inPosition=True,
            )
            await self.assert_command_replied(cmd=mtdomecom.CommandName.MOVE_EL)
            await self.assert_command_replied(cmd=mtdomecom.CommandName.STOP_EL)

    async def test_do_stop(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            # Set the TAI time in the mock controller for easier control
            self.csc.mtdome_com.mock_ctrl.current_tai = utils.current_tai()

            await self.assert_next_sample(
                topic=self.remote.evt_azMotion,
                state=MotionState.PARKED,
                inPosition=True,
            )

            # First the AMCS needs to be moving before it can be stopped.
            desired_position = 40
            desired_velocity = 0.1
            await self.remote.cmd_moveAz.set_start(
                position=desired_position,
                velocity=desired_velocity,
                timeout=STD_TIMEOUT,
            )

            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1
            self.csc.mtdome_com.mock_ctrl.amcs.current_state = MotionState.MOVING.name
            await self.csc.mtdome_com.status_amcs()
            await self.assert_next_sample(
                topic=self.remote.evt_azMotion,
                state=MotionState.MOVING,
            )
            await self.assert_command_replied(cmd=mtdomecom.CommandName.MOVE_AZ)

            sub_system_ids = (
                SubSystemId.AMCS
                | SubSystemId.LWSCS
                | SubSystemId.APSCS
                | SubSystemId.LCS
                | SubSystemId.THCS
                | SubSystemId.MONCS
            )
            await self.remote.cmd_stop.set_start(
                engageBrakes=False,
                subSystemIds=sub_system_ids,
            )

            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1
            await self.csc.mtdome_com.status_amcs()
            await self.assert_next_sample(
                topic=self.remote.evt_azMotion,
                state=MotionState.STOPPED,
                inPosition=True,
            )
            await self.assert_command_replied(cmd="stop")

            await self.csc.mtdome_com.status_lwscs()
            await self.assert_next_sample(
                topic=self.remote.evt_elMotion,
                state=MotionState.STOPPED_BRAKED,
                inPosition=True,
            )

    async def test_do_crawlAz(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            # Set the TAI time in the mock controller for easier control
            self.csc.mtdome_com.mock_ctrl.current_tai = utils.current_tai()
            self.csc.mtdome_com.mock_ctrl.amcs.current_state = MotionState.MOVING.name

            await self.assert_next_sample(
                topic=self.remote.evt_azMotion,
                state=MotionState.PARKED,
                inPosition=True,
            )

            desired_velocity = 0.1
            await self.remote.cmd_crawlAz.set_start(
                velocity=desired_velocity,
                timeout=STD_TIMEOUT,
            )
            data = await self.assert_next_sample(
                topic=self.remote.evt_azTarget,
            )
            await self.assert_command_replied(cmd=mtdomecom.CommandName.CRAWL_AZ)
            assert np.isnan(data.position)
            assert math.isclose(desired_velocity, data.velocity, abs_tol=1e-7)

            # Give some time to the mock device to move.
            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1

            # Now also check the azMotion event.
            await self.csc.mtdome_com.status_amcs()
            amcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.AMCS.value]
            assert amcs_status["status"]["status"] == MotionState.CRAWLING.name
            await self.assert_next_sample(
                topic=self.remote.evt_azMotion,
                state=MotionState.CRAWLING,
                inPosition=True,
            )

    async def test_do_crawlEl(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            # Set the TAI time in the mock controller for easier control
            self.csc.mtdome_com.mock_ctrl.current_tai = 65000000
            # Set the mock device status TAI time to the mock controller time
            # for easier control
            self.csc.mtdome_com.mock_ctrl.lwscs.command_time_tai = self.csc.mtdome_com.mock_ctrl.current_tai
            # Set LWSCS state to skip most of the startup states.
            self.csc.mtdome_com.mock_ctrl.lwscs.current_state = MotionState.MOVING.name

            await self.assert_next_sample(
                topic=self.remote.evt_elMotion,
                state=MotionState.STOPPED_BRAKED,
                inPosition=True,
            )

            desired_velocity = 0.1
            await self.remote.cmd_crawlEl.set_start(
                velocity=desired_velocity,
                timeout=STD_TIMEOUT,
            )
            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1
            data = await self.assert_next_sample(
                topic=self.remote.evt_elTarget,
            )
            await self.assert_command_replied(cmd=mtdomecom.CommandName.CRAWL_EL)
            assert np.isnan(data.position)
            assert math.isclose(desired_velocity, data.velocity, abs_tol=1e-7)

            # Now also check the elMotion event.
            await self.csc.mtdome_com.status_lwscs()
            lwscs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.LWSCS.value]
            assert lwscs_status["status"]["status"] == MotionState.MOVING.name
            await self.assert_next_sample(
                topic=self.remote.evt_elMotion,
                state=MotionState.MOVING,
                inPosition=False,
            )

    async def test_do_setLouvers(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            # This will succeed because the louver is enabled.
            louver_id = 11
            target_position = 100
            desired_position = np.full(mtdomecom.LCS_NUM_LOUVERS, -1.0, dtype=float)
            desired_position[louver_id] = target_position
            await self.remote.cmd_setLouvers.set_start(
                position=desired_position.tolist(),
                timeout=STD_TIMEOUT,
            )
            await self.assert_command_replied(cmd=mtdomecom.CommandName.SET_LOUVERS)

            # This will fail because the louver is disabled.
            louver_id = 5
            desired_position = np.full(mtdomecom.LCS_NUM_LOUVERS, -1.0, dtype=float)
            desired_position[louver_id] = target_position
            with pytest.raises(salobj.AckError):
                await self.remote.cmd_setLouvers.set_start(
                    position=desired_position.tolist(),
                    timeout=STD_TIMEOUT,
                )

    async def test_do_closeLouvers(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()
            await self.remote.cmd_closeLouvers.set_start()
            await self.assert_command_replied(cmd=mtdomecom.CommandName.CLOSE_LOUVERS)

    async def test_do_stopLouvers(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()
            await self.remote.cmd_stop.set_start(engageBrakes=False, subSystemIds=SubSystemId.LCS)

    async def _open_shutters(self) -> None:
        # Set the TAI time in the controller for easier control.
        self.csc.mtdome_com.mock_ctrl.current_tai = 65000000

        await self.remote.cmd_openShutter.set_start()
        await self.assert_command_replied(cmd=mtdomecom.CommandName.OPEN_SHUTTER)

        self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1
        await self.csc.mtdome_com.status_apscs()
        apscs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.APSCS.value]
        assert apscs_status["status"]["status"] == [
            MotionState.LP_DISENGAGING.name,
            MotionState.LP_DISENGAGING.name,
        ]
        assert (
            apscs_status["positionActual"] == [mtdomecom.APSCS_CLOSED_POSITION] * mtdomecom.APSCS_NUM_SHUTTERS
        )

    async def _validate_aperture_status_at_time(
        self, time: float, state_to_set: MotionState, expected_state: MotionState, expected_position: float
    ) -> None:
        self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + float(time)
        self.csc.mtdome_com.mock_ctrl.apscs.current_state = [state_to_set.name] * mtdomecom.APSCS_NUM_SHUTTERS
        await self.csc.mtdome_com.status_apscs()
        apscs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.APSCS.value]
        assert apscs_status["status"]["status"] == [expected_state.name, expected_state.name]
        assert apscs_status["positionActual"] == [expected_position] * mtdomecom.APSCS_NUM_SHUTTERS

    async def test_open_and_close_shutter_with_and_without_power_off(self) -> None:
        for switch_motors_off in [False, True]:
            with self.subTest(switch_motors_off=switch_motors_off):
                async with self.make_csc(
                    initial_state=salobj.State.STANDBY,
                    config_dir=CONFIG_DIR,
                    simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
                ):
                    await self.set_csc_to_enabled()
                    await self._open_shutters()

                    await self._validate_aperture_status_at_time(
                        10.1,
                        MotionState.OPENING,
                        MotionState.PROXIMITY_OPEN_LS_ENGAGED,
                        mtdomecom.APSCS_OPEN_POSITION,
                    )

                    self.csc.mtdome_com.mock_ctrl.current_tai = (
                        self.csc.mtdome_com.mock_ctrl.current_tai + 0.1
                    )
                    for expected_state in [
                        MotionState.FINAL_UP_OPEN_LS_ENGAGED.name,
                        MotionState.FINAL_LOW_OPEN_LS_ENGAGED.name,
                        MotionState.STOPPING.name,
                        MotionState.STOPPED.name,
                        MotionState.ENGAGING_BRAKES.name,
                        MotionState.BRAKES_ENGAGED.name,
                        MotionState.GO_STATIONARY.name,
                        MotionState.DISABLING_MOTOR_POWER.name,
                        MotionState.MOTOR_POWER_OFF.name,
                        MotionState.OPEN.name,
                    ]:
                        await self.csc.mtdome_com.status_apscs()
                        apscs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.APSCS.value]
                        assert apscs_status["status"]["status"] == [expected_state, expected_state]
                        assert (
                            apscs_status["positionActual"]
                            == [mtdomecom.APSCS_OPEN_POSITION] * mtdomecom.APSCS_NUM_SHUTTERS
                        )

                        data = await self.assert_next_sample(topic=self.remote.evt_shutterMotion)
                        for i in range(len(data.state)):
                            in_position = data.inPosition[i]
                            in_position_state = (
                                MotionState(data.state[i])
                                in mtdomecom.IN_POSITION_STATES_DICT[mtdomecom.LlcName.APSCS]
                            )
                            assert (in_position and in_position_state) or (
                                not in_position and not in_position_state
                            )

                    assert self.csc.mtdome_com is not None
                    self.csc.mtdome_com.mock_ctrl.apscs.motors_powered_off = [
                        switch_motors_off,
                        switch_motors_off,
                    ]

                    await self.remote.cmd_closeShutter.set_start()
                    await self.assert_command_replied(cmd=mtdomecom.CommandName.CLOSE_SHUTTER)

                    await self.csc.mtdome_com.status_apscs()
                    apscs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.APSCS.value]
                    assert apscs_status["status"]["status"] == [
                        MotionState.ENABLING_MOTOR_POWER.name,
                        MotionState.ENABLING_MOTOR_POWER.name,
                    ]
                    assert (
                        apscs_status["positionActual"]
                        == [mtdomecom.APSCS_OPEN_POSITION] * mtdomecom.APSCS_NUM_SHUTTERS
                    )

                    # Swtich the motors on in case they were switched off.
                    self.csc.mtdome_com.mock_ctrl.apscs.motors_powered_off = [False, False]

                    await self._validate_aperture_status_at_time(
                        10.1,
                        MotionState.CLOSING,
                        MotionState.PROXIMITY_CLOSED_LS_ENGAGED,
                        mtdomecom.APSCS_CLOSED_POSITION,
                    )
                    self.csc.mtdome_com.mock_ctrl.current_tai = (
                        self.csc.mtdome_com.mock_ctrl.current_tai + 10.1
                    )
                    self.csc.mtdome_com.mock_ctrl.apscs.current_state = [
                        MotionState.CLOSING.name
                    ] * mtdomecom.APSCS_NUM_SHUTTERS
                    await self.csc.mtdome_com.status_apscs()
                    apscs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.APSCS.value]
                    assert apscs_status["status"]["status"] == [
                        MotionState.PROXIMITY_CLOSED_LS_ENGAGED.name,
                        MotionState.PROXIMITY_CLOSED_LS_ENGAGED.name,
                    ]

                    # Get the latest telemetry values. This way, the telemetry
                    # doesn't need to be requested via salobj.
                    telemetry = self.csc.tel_apertureShutter.data
                    assert math.isclose(telemetry.positionActual[0], mtdomecom.APSCS_CLOSED_POSITION)
                    assert math.isclose(telemetry.positionActual[1], mtdomecom.APSCS_CLOSED_POSITION)
                    # Assert there are no -0.0 values.
                    assert math.copysign(1, telemetry.positionActual[0]) > 0
                    assert math.copysign(1, telemetry.positionActual[1]) > 0

    async def test_do_stopShutter_with_and_without_power_off(self) -> None:
        expected_stop_position = 52.0
        for switch_motors_off in [False, True]:
            with self.subTest(switch_motors_off=switch_motors_off):
                async with self.make_csc(
                    initial_state=salobj.State.STANDBY,
                    config_dir=CONFIG_DIR,
                    simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
                ):
                    await self.set_csc_to_enabled()
                    await self._open_shutters()

                    await self._validate_aperture_status_at_time(
                        5.1, MotionState.OPENING, MotionState.OPENING, expected_stop_position
                    )

                    await self.remote.cmd_stop.set_start(engageBrakes=False, subSystemIds=SubSystemId.APSCS)
                    await self.assert_command_replied(cmd="stop")
                    await self._validate_aperture_status_at_time(
                        0.1, MotionState.STOPPED, MotionState.STOPPED, expected_stop_position
                    )

                    assert self.csc.mtdome_com is not None
                    self.csc.mtdome_com.mock_ctrl.apscs.motors_powered_off = [
                        switch_motors_off,
                        switch_motors_off,
                    ]

                    await self.remote.cmd_closeShutter.set_start()
                    await self.assert_command_replied(cmd=mtdomecom.CommandName.CLOSE_SHUTTER)
                    await self._validate_aperture_status_at_time(
                        0.0, MotionState.CLOSING, MotionState.CLOSING, expected_stop_position
                    )

    async def test_do_park(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            # Set the TAI time in the mock controller for easier control
            self.csc.mtdome_com.mock_ctrl.current_tai = utils.current_tai()

            # This event gets emitted as soon as the CSC has started.
            await self.assert_next_sample(
                topic=self.remote.evt_azMotion,
                state=MotionState.PARKED,
                inPosition=True,
            )

            await self.remote.cmd_park.set_start()
            await self.assert_next_sample(
                topic=self.remote.evt_azTarget,
                position=360.0 - mtdomecom.DOME_AZIMUTH_OFFSET,
                velocity=0,
            )
            await self.assert_command_replied(cmd=mtdomecom.CommandName.PARK)

            # No new azMotion event gets emitted since the PARKED event already
            # was emitted and AMCS has not changed status since, so we're done.

    async def test_do_stop_and_brake(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            # Set the TAI time in the mock controller for easier control
            self.csc.mtdome_com.mock_ctrl.current_tai = utils.current_tai()

            await self.assert_next_sample(
                topic=self.remote.evt_azMotion,
                state=MotionState.PARKED,
                inPosition=True,
            )

            # First the AMCS needs to be moving before it can be stopped.
            desired_position = 40
            desired_velocity = 0.1
            await self.remote.cmd_moveAz.set_start(
                position=desired_position,
                velocity=desired_velocity,
                timeout=STD_TIMEOUT,
            )

            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1
            self.csc.mtdome_com.mock_ctrl.amcs.current_state = MotionState.MOVING.name
            await self.assert_command_replied(cmd=mtdomecom.CommandName.MOVE_AZ)

            sub_system_ids = (
                SubSystemId.AMCS
                | SubSystemId.LWSCS
                | SubSystemId.APSCS
                | SubSystemId.LCS
                | SubSystemId.THCS
                | SubSystemId.MONCS
            )
            await self.remote.cmd_stop.set_start(
                engageBrakes=True,
                subSystemIds=sub_system_ids,
            )

            # Give some time to the mock device to move.
            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1
            await self.assert_command_replied(cmd="stop")

            # Now also check the azMotion event.
            await self.csc.mtdome_com.status_amcs()
            amcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.AMCS.value]
            assert amcs_status["status"]["status"] == MotionState.STOPPED.name

            data = await self.assert_next_sample(topic=self.remote.evt_azMotion)
            in_position = data.inPosition
            in_position = MotionState(data.state) in mtdomecom.IN_POSITION_STATES_DICT[mtdomecom.LlcName.AMCS]
            assert (in_position and in_position) or (not in_position and not in_position)

    async def test_do_setTemperature(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()
            desired_temperature = 10.0
            await self.remote.cmd_setTemperature.set_start(
                temperature=desired_temperature,
                timeout=STD_TIMEOUT,
            )
            await self.assert_command_replied(cmd=mtdomecom.CommandName.SET_TEMPERATURE)

    async def test_config(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            # All values are below the limits.
            system = mtdomecom.LlcName.AMCS
            settings = [
                {"target": "jmax", "setting": [1.0]},
                {"target": "amax", "setting": [0.5]},
                {"target": "vmax", "setting": [1.0]},
            ]
            await self.csc.mtdome_com.config_llcs(system, settings)

            # The value of AMCS amax is too high.
            system = mtdomecom.LlcName.AMCS
            settings = [
                {"target": "jmax", "setting": [1.0]},
                {"target": "amax", "setting": [1.0]},
                {"target": "vmax", "setting": [1.0]},
            ]
            with pytest.raises(ValueError):
                await self.csc.mtdome_com.config_llcs(system, settings)

            # The value of AMCS amax is too low.
            system = mtdomecom.LlcName.AMCS
            settings = [
                {"target": "jmax", "setting": [1.0]},
                {"target": "amax", "setting": [-0.5]},
                {"target": "vmax", "setting": [1.0]},
            ]
            with pytest.raises(ValueError):
                await self.csc.mtdome_com.config_llcs(system, settings)

            # The param AMCS smax doesn't exist.
            system = mtdomecom.LlcName.AMCS
            settings = [
                {"target": "jmax", "setting": [1.0]},
                {"target": "amax", "setting": [0.5]},
                {"target": "vmax", "setting": [1.0]},
                {"target": "smax", "setting": [1.0]},
            ]
            with pytest.raises(KeyError):
                await self.csc.mtdome_com.config_llcs(system, settings)

            # No parameter can be missing.
            system = mtdomecom.LlcName.AMCS
            settings = [
                {"target": "jmax", "setting": [1.0]},
                {"target": "amax", "setting": [0.5]},
            ]
            with pytest.raises(KeyError):
                await self.csc.mtdome_com.config_llcs(system, settings)

    async def validate_configuration_values(self, config_file: str) -> None:
        if config_file == "_init.yaml":
            await salobj.set_summary_state(remote=self.remote, state=salobj.State.ENABLED)
        else:
            await salobj.set_summary_state(
                remote=self.remote, state=salobj.State.ENABLED, override=config_file
            )

        config_jmax = math.degrees(self.csc.mtdome_com.mock_ctrl.amcs.jmax)
        config_amax = math.degrees(self.csc.mtdome_com.mock_ctrl.amcs.amax)
        config_vmax = math.degrees(self.csc.mtdome_com.mock_ctrl.amcs.vmax)

        await self.csc.mtdome_com.status_amcs()
        data = await self.assert_next_sample(topic=self.remote.evt_azConfigurationApplied)
        with open(CONFIG_DIR / config_file) as config_file:  # type: ignore
            config_data = yaml.safe_load(config_file)
            if (
                config_data["amcs_vmax"] == -1
                or config_data["amcs_amax"] == -1
                or config_data["amcs_jmax"] == -1
            ):
                expected_jmax = math.degrees(mtdomecom.AMCS_JMAX)
                expected_amax = math.degrees(mtdomecom.AMCS_AMAX)
                expected_vmax = math.degrees(mtdomecom.AMCS_VMAX)
            else:
                expected_jmax = config_data["amcs_jmax"]
                expected_amax = config_data["amcs_amax"]
                expected_vmax = config_data["amcs_vmax"]

            assert config_jmax == pytest.approx(expected_jmax)
            assert config_amax == pytest.approx(expected_amax)
            assert config_vmax == pytest.approx(expected_vmax)

            if data.jmax != pytest.approx(expected_jmax):
                # Due to the status task, the azConfigurationApplied event can
                # be sent before the config values have been applied. In that
                # case a second azConfigurationApplied event will be emitted.
                data = await self.assert_next_sample(topic=self.remote.evt_azConfigurationApplied)
            assert data.jmax == pytest.approx(expected_jmax)
            assert data.amax == pytest.approx(expected_amax)
            assert data.vmax == pytest.approx(expected_vmax)

        await salobj.set_summary_state(remote=self.remote, state=salobj.State.STANDBY)

    async def test_configure(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.validate_configuration_values(config_file="_init.yaml")
            await self.validate_configuration_values(config_file="config_for_friction_drive_system.yaml")
            await self.validate_configuration_values(
                config_file="config_for_friction_drive_system_with_four_motors.yaml"
            )

    async def test_do_fans(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            # Set the TAI time in the mock controller for easier control
            self.csc.mtdome_com.mock_ctrl.current_tai = utils.current_tai()
            # Set the mock device status TAI time to the mock controller time
            # for easier control
            self.csc.mtdome_com.mock_ctrl.amcs.command_time_tai = self.csc.mtdome_com.mock_ctrl.current_tai

            await self.csc.mtdome_com.write_then_read_reply(command=mtdomecom.CommandName.FANS, speed=50.0)
            await self.assert_command_replied(cmd=mtdomecom.CommandName.FANS)

            # Give some time to the mock device to move.
            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1

            await self.csc.mtdome_com.status_amcs()
            amcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.AMCS.value]
            assert amcs_status["status"]["status"] == MotionState.PARKED.name
            assert amcs_status["status"]["fans"] == pytest.approx(50.0)

    async def test_do_inflate(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            # Set the TAI time in the mock controller for easier control
            self.csc.mtdome_com.mock_ctrl.current_tai = utils.current_tai()
            # Set the mock device status TAI time to the mock controller time
            # for easier control
            self.csc.mtdome_com.mock_ctrl.amcs.command_time_tai = self.csc.mtdome_com.mock_ctrl.current_tai

            await self.csc.mtdome_com.write_then_read_reply(
                command=mtdomecom.CommandName.INFLATE, action=OnOff.ON.value
            )
            await self.assert_command_replied(cmd=mtdomecom.CommandName.INFLATE)

            # Give some time to the mock device to move.
            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1

            await self.csc.mtdome_com.status_amcs()
            amcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.AMCS.value]
            assert amcs_status["status"]["status"] == MotionState.INFLATING.name
            assert amcs_status["status"]["inflate"] == OnOff.ON.value

            await self.csc.mtdome_com.status_amcs()
            amcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.AMCS.value]
            assert amcs_status["status"]["status"] == MotionState.INFLATED.name
            assert amcs_status["status"]["inflate"] == OnOff.ON.value

            for _ in range(2):
                await self.csc.mtdome_com.status_amcs()
                amcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.AMCS.value]
                assert amcs_status["status"]["status"] == MotionState.PARKED.name
                assert amcs_status["status"]["inflate"] == OnOff.ON.value

    async def check_brakes_event(self) -> None:
        # The fact that the event is sent means that the values of
        # brakes has changed.
        await self.assert_next_sample(topic=self.remote.evt_brakesEngaged)

    async def test_status(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            # It should be possible to always execute the status command but
            # the connection with the lower level components only gets made in
            # DISABLED and ENABLED state so that's why the state gets set to
            # ENABLED here.
            await self.set_csc_to_enabled()

            # Reset the brakes engaged bitmask to ensure that the event is
            # sent every time.
            self.csc.brakes_engaged_bitmask = 0

            await self.csc.mtdome_com.status_amcs()
            amcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.AMCS.value]
            assert amcs_status["status"]["status"] == MotionState.PARKED.name
            assert math.isclose(amcs_status["positionActual"], 328.0)
            await self.assert_next_sample(
                topic=self.remote.evt_azMotion,
                state=MotionState.PARKED,
                inPosition=True,
            )
            await self.check_brakes_event()

            await self.csc.mtdome_com.status_apscs()
            apscs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.APSCS.value]
            assert apscs_status["status"]["status"] == [
                MotionState.CLOSED.name,
                MotionState.CLOSED.name,
            ]
            assert apscs_status["positionActual"] == [0.0, 0.0]
            await self.check_brakes_event()

            await self.csc.mtdome_com.status_lcs()
            lcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.LCS.value]
            assert (
                lcs_status["status"]["status"]
                == [mtdomecom.InternalMotionState.STATIONARY.name] * mtdomecom.LCS_NUM_LOUVERS
            )
            assert lcs_status["positionActual"] == [0.0] * mtdomecom.LCS_NUM_LOUVERS
            await self.check_brakes_event()

            await self.csc.mtdome_com.status_lwscs()
            lwscs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.LWSCS.value]
            assert lwscs_status["status"]["status"] == mtdomecom.InternalMotionState.STATIONARY.name
            assert lwscs_status["positionActual"] == 0
            await self.assert_next_sample(
                topic=self.remote.evt_elMotion,
                state=MotionState.STOPPED_BRAKED,
                inPosition=True,
            )
            await self.check_brakes_event()

            # Reset the MonCS events so they get emitted when requesting
            # the MonCS status.
            for evt_name in mtdomecom.MONCS_EVENT_NAMES.keys():
                evt = getattr(self.csc, f"evt_{evt_name}")
                evt._has_data = False
            await self.csc.mtdome_com.status_moncs()
            moncs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.MONCS.value]

            assert moncs_status[f"interlocks{mtdomecom.LlcName.AMCS.value}"]["gisA3Active"] is False
            for evt_name in mtdomecom.MONCS_EVENT_NAMES.keys():
                evt = getattr(self.remote, f"evt_{evt_name}")
                self.csc.log.debug(f"Waiting for {evt_name=}.")
                await evt.aget()

            await self.csc.mtdome_com.status_thcs()
            thcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.THCS.value]
            assert thcs_status["status"]["status"] == MotionState.DISABLED.name
            assert thcs_status["driveTemperature"] == [0.0] * mtdomecom.THCS_NUM_MOTOR_DRIVE_TEMPERATURES

            await self.csc.mtdome_com.status_rad()
            rad_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.RAD.value]
            assert rad_status["status"]["status"] == [MotionState.CLOSED.name] * mtdomecom.RAD_NUM_DOORS
            assert rad_status["positionActual"] == [0.0] * mtdomecom.RAD_NUM_DOORS
            await self.check_brakes_event()

            await self.csc.mtdome_com.status_cbcs()
            cbcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.CBCS.value]
            assert cbcs_status["fuseIntervention"] == [False] * mtdomecom.CBCS_NUM_CAPACITOR_BANKS
            assert cbcs_status["smokeDetected"] == [False] * mtdomecom.CBCS_NUM_CAPACITOR_BANKS
            assert cbcs_status["highTemperature"] == [False] * mtdomecom.CBCS_NUM_CAPACITOR_BANKS
            assert cbcs_status["lowResidualVoltage"] == [False] * mtdomecom.CBCS_NUM_CAPACITOR_BANKS
            assert cbcs_status["doorOpen"] == [False] * mtdomecom.CBCS_NUM_CAPACITOR_BANKS
            await self.check_brakes_event()

            await self.csc.mtdome_com.status_llc()
            control_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.LLC.value]
            assert control_status["control_mode"] == "remote"

    async def test_status_error(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            # Introduce error messages. This will be improved once error codes
            # have been specified in a future Dome Software meeting.
            expected_messages = [
                {"code": 100, "description": "Drive 1 temperature too high"},
                {"code": 100, "description": "Drive 2 temperature too high"},
            ]
            expected_fault_code = ", ".join(
                [f"{message['code']}={message['description']}" for message in expected_messages]
            )
            self.csc.mtdome_com.mock_ctrl.amcs.messages = expected_messages
            await self.csc.mtdome_com.status_amcs()
            amcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.AMCS.value]
            assert amcs_status["status"]["status"] == MotionState.PARKED.name
            assert amcs_status["status"]["messages"] == expected_messages
            assert math.isclose(amcs_status["positionActual"], 328.0)
            await self.assert_next_sample(
                topic=self.remote.evt_azEnabled,
                state=EnabledState.FAULT,
                faultCode=expected_fault_code,
            )

    async def test_exitFault(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            # Set the TAI time in the mock controller for easier control
            self.csc.mtdome_com.mock_ctrl.current_tai = utils.current_tai()

            await self.csc.mtdome_com.status_amcs()
            await self.assert_next_sample(
                topic=self.remote.evt_azMotion,
                state=MotionState.PARKED,
                inPosition=True,
            )

            # First the AMCS needs to be moving before it can be stopped.
            desired_position = 40
            desired_velocity = 0.1
            await self.remote.cmd_moveAz.set_start(
                position=desired_position,
                velocity=desired_velocity,
                timeout=STD_TIMEOUT,
            )
            await self.assert_command_replied(cmd=mtdomecom.CommandName.MOVE_AZ)

            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1
            self.csc.mtdome_com.mock_ctrl.amcs.current_state = MotionState.MOVING.name

            await self.csc.mtdome_com.status_amcs()
            await self.assert_next_sample(
                topic=self.remote.evt_azMotion,
                state=MotionState.MOVING,
            )

            # Prepare the lower level components
            current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1
            az_drives_in_error = [1, 1, 0, 0, 0]
            await self.csc.mtdome_com.mock_ctrl.amcs.set_fault(current_tai, az_drives_in_error)
            aps_drives_in_error = [1, 1, 0, 0]
            await self.csc.mtdome_com.mock_ctrl.apscs.set_fault(current_tai, aps_drives_in_error)
            self.csc.mtdome_com.mock_ctrl.amcs._commanded_motion_state = MotionState.ERROR

            # Make sure that the Enabled events are sent.
            await self.csc.mtdome_com.status_amcs()
            await self.csc.mtdome_com.status_apscs()
            await self.assert_next_sample(topic=self.remote.evt_azEnabled, state=EnabledState.FAULT)
            await self.assert_next_sample(topic=self.remote.evt_shutterEnabled, state=EnabledState.FAULT)

            await self.csc.mtdome_com.status_amcs()
            amcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.AMCS.value]
            assert amcs_status["status"]["status"] == MotionState.ERROR.name

            await self.remote.cmd_exitFault.set_start(
                subSystemIds=SubSystemId.AMCS | SubSystemId.APSCS | SubSystemId.LCS
            )
            await self.assert_command_replied(cmd=mtdomecom.CommandName.EXIT_FAULT_AZ)
            await self.assert_command_replied(cmd=mtdomecom.CommandName.EXIT_FAULT_SHUTTER)

            az_reset = [1, 1, 0, 0, 0]
            await self.remote.cmd_resetDrivesAz.set_start(reset=az_reset)
            await self.assert_command_replied(cmd=mtdomecom.CommandName.RESET_DRIVES_AZ)
            aps_reset = [1, 1, 0, 0]
            await self.remote.cmd_resetDrivesShutter.set_start(reset=aps_reset)
            await self.assert_command_replied(cmd=mtdomecom.CommandName.RESET_DRIVES_SHUTTER)
            await self.remote.cmd_exitFault.set_start(
                subSystemIds=SubSystemId.AMCS
                | SubSystemId.APSCS
                | SubSystemId.LWSCS
                | SubSystemId.MONCS
                | SubSystemId.LCS
                | SubSystemId.THCS
            )
            await self.assert_command_replied(cmd=mtdomecom.CommandName.EXIT_FAULT_AZ)
            await self.assert_command_replied(cmd=mtdomecom.CommandName.EXIT_FAULT_SHUTTER)

            # Make sure that the Enabled events are sent.
            await self.csc.mtdome_com.status_amcs()
            await self.csc.mtdome_com.status_apscs()
            await self.assert_next_sample(topic=self.remote.evt_azEnabled, state=EnabledState.ENABLED)
            await self.assert_next_sample(topic=self.remote.evt_shutterEnabled, state=EnabledState.ENABLED)

            await self.csc.mtdome_com.status_amcs()
            amcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.AMCS.value]
            assert amcs_status["status"]["status"] == mtdomecom.InternalMotionState.STATIONARY.name

            await self.csc.mtdome_com.status_apscs()
            apscs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.APSCS.value]
            assert apscs_status["status"]["status"] == [
                mtdomecom.InternalMotionState.STATIONARY.name,
                mtdomecom.InternalMotionState.STATIONARY.name,
            ]
            assert math.isclose(apscs_status["positionActual"][0], 0.0, abs_tol=0.001)
            assert math.isclose(apscs_status["positionActual"][1], 0.0, abs_tol=0.001)

            await self.csc.mtdome_com.status_lcs()
            lcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.LCS.value]
            assert (
                lcs_status["status"]["status"]
                == [mtdomecom.InternalMotionState.STATIONARY.name] * mtdomecom.LCS_NUM_LOUVERS
            )
            assert lcs_status["positionActual"] == [0.0] * mtdomecom.LCS_NUM_LOUVERS

            await self.csc.mtdome_com.status_lwscs()
            lwscs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.LWSCS.value]
            assert lwscs_status["status"]["status"] == mtdomecom.InternalMotionState.STATIONARY.name
            assert lwscs_status["positionActual"] == 0

            await self.csc.mtdome_com.status_thcs()
            thcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.THCS.value]
            assert thcs_status["status"]["status"] == mtdomecom.InternalMotionState.STATIONARY.name
            assert thcs_status["driveTemperature"] == [0.0] * mtdomecom.THCS_NUM_MOTOR_DRIVE_TEMPERATURES

    async def test_setZeroAz(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            # Set the TAI time in the mock controller for easier control
            self.csc.mtdome_com.mock_ctrl.current_tai = utils.current_tai()

            await self.assert_next_sample(
                topic=self.remote.evt_azMotion,
                state=MotionState.PARKED,
                inPosition=True,
            )

            # Compensate for the dome azimuth offset.
            desired_position = utils.angle_wrap_nonnegative(2.0 - mtdomecom.DOME_AZIMUTH_OFFSET).degree
            desired_velocity = 0.0
            await self.remote.cmd_moveAz.set_start(
                position=desired_position,
                velocity=desired_velocity,
                timeout=STD_TIMEOUT,
            )
            await self.assert_command_replied(cmd=mtdomecom.CommandName.MOVE_AZ)
            data = await self.assert_next_sample(topic=self.remote.evt_azTarget, position=desired_position)
            assert math.isclose(desired_velocity, data.velocity, abs_tol=1e-7)

            # Give some time to the mock device to move.
            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1
            self.csc.mtdome_com.mock_ctrl.amcs.current_state = MotionState.MOVING.name

            # Now also check the azMotion event.
            await self.csc.mtdome_com.status_amcs()
            amcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.AMCS.value]
            assert amcs_status["status"]["status"] == MotionState.MOVING.name

            # Cannot set to zero while AMCS is MOVING
            with salobj.assertRaisesAckError():
                await self.remote.cmd_setZeroAz.set_start()

            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 2.0
            await self.csc.mtdome_com.status_amcs()
            amcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.AMCS.value]
            assert amcs_status["positionActual"] == pytest.approx(330.0)
            assert amcs_status["status"]["status"] == MotionState.STOPPED.name

            await self.remote.cmd_setZeroAz.set_start()
            await self.assert_command_replied(cmd="setZeroAz")

            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1
            await self.csc.mtdome_com.status_amcs()
            amcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.AMCS.value]
            assert amcs_status["positionActual"] == pytest.approx(328.0)
            assert amcs_status["status"]["status"] == MotionState.STOPPED.name

    async def test_calibrateEl(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            # Set the TAI time in the mock controller for easier control
            self.csc.mtdome_com.mock_ctrl.current_tai = utils.current_tai()
            # Set LWSCS state to skip most of the startup states.
            self.csc.mtdome_com.mock_ctrl.lwscs.current_state = MotionState.MOVING.name

            await self.assert_next_sample(
                topic=self.remote.evt_elMotion,
                state=MotionState.STOPPED_BRAKED,
                inPosition=True,
            )

            desired_position = 20.0
            await self.remote.cmd_moveEl.set_start(
                position=desired_position,
                timeout=STD_TIMEOUT,
            )
            await self.assert_command_replied(cmd=mtdomecom.CommandName.MOVE_EL)
            await self.assert_next_sample(topic=self.remote.evt_elTarget, position=desired_position)

            # Give some time to the mock device to move.
            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1
            self.csc.mtdome_com.mock_ctrl.lwscs.current_state = MotionState.MOVING.name

            # Now also check the elMotion event.
            await self.csc.mtdome_com.status_lwscs()
            lwscs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.LWSCS.value]
            assert lwscs_status["status"]["status"] == MotionState.MOVING.name

            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 12.0
            await self.csc.mtdome_com.status_lwscs()
            lwscs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.LWSCS.value]
            assert lwscs_status["positionActual"] == pytest.approx(20.0)
            assert lwscs_status["status"]["status"] == MotionState.STOPPING.name

            for _ in range(2):
                await self.csc.mtdome_com.status_lwscs()
                lwscs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.LWSCS.value]
                assert lwscs_status["positionActual"] == pytest.approx(20.0)
                assert lwscs_status["status"]["status"] == MotionState.STOPPED.name

            await self.remote.cmd_calibrateEl.set_start()
            await self.assert_command_replied(cmd="calibrateEl")

            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1
            await self.csc.mtdome_com.status_lwscs()
            lwcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.LWSCS.value]
            assert lwcs_status["positionActual"] == pytest.approx(0.0)
            assert lwcs_status["status"]["status"] == mtdomecom.InternalMotionState.STATIONARY.name

    async def test_homeShutter(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            initial_position_actual = np.full(mtdomecom.APSCS_NUM_SHUTTERS, 0.0, dtype=float)
            self.csc.mtdome_com.mock_ctrl.apscs.position_actual = initial_position_actual

            # Set the TAI time in the mock controller for easier control
            self.csc.mtdome_com.mock_ctrl.current_tai = utils.current_tai()

            await self.csc.mtdome_com.status_apscs()
            status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.APSCS.value]
            assert status["positionActual"] == initial_position_actual.tolist()

            sub_system_ids = SubSystemId.APSCS
            await self.remote.cmd_home.set_start(subSystemIds=sub_system_ids, direction=OpenClose.CLOSE)
            await self.assert_command_replied(cmd="home")

            self.csc.mtdome_com.mock_ctrl.current_tai = self.csc.mtdome_com.mock_ctrl.current_tai + 0.1
            await self.csc.mtdome_com.status_apscs()
            status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.APSCS.value]
            assert status["positionActual"] == np.zeros(mtdomecom.APSCS_NUM_SHUTTERS, dtype=float).tolist()

    async def validate_operational_mode(self, operational_mode: OperationalMode, sub_system_ids: int) -> None:
        await self.assert_command_replied(cmd="setOperationalMove")

        # Dictionary to look up which status telemetry function to call for
        # which sub_system.
        status_dict = {
            SubSystemId.AMCS: self.csc.mtdome_com.status_amcs,
            SubSystemId.APSCS: self.csc.mtdome_com.status_apscs,
            SubSystemId.CBCS: self.csc.mtdome_com.status_cbcs,
            SubSystemId.CSCS: self.csc.mtdome_com.status_cscs,
            SubSystemId.LCS: self.csc.mtdome_com.status_lcs,
            SubSystemId.LWSCS: self.csc.mtdome_com.status_lwscs,
            SubSystemId.MONCS: self.csc.mtdome_com.status_moncs,
            SubSystemId.RAD: self.csc.mtdome_com.status_rad,
            SubSystemId.THCS: self.csc.mtdome_com.status_thcs,
        }
        events_to_check = set()
        for sub_system_id in SubSystemId:
            if sub_system_id & sub_system_ids:
                func = status_dict[sub_system_id]
                name = mtdomecom.LlcNameDict[sub_system_id]
                await func()
                if name in self.csc.mtdome_com.lower_level_status:
                    status = self.csc.mtdome_com.lower_level_status[name]
                    # Not all statuses contain an operationalMode.
                    if "operationalMode" in status["status"]:
                        assert status["status"]["operationalMode"] == operational_mode.name
                        events_to_check.add(sub_system_id.value)

        events_recevied = set()
        for _ in range(len(events_to_check)):
            data = await self.assert_next_sample(
                topic=self.remote.evt_operationalMode,
                timeout=STD_TIMEOUT,
            )
            assert data.operationalMode == operational_mode.value
            events_recevied.add(data.subSystemId)

        assert sorted(events_to_check) == sorted(events_recevied)

    async def test_do_setOperationalMode(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            # Test with one lower level component.
            operational_mode = OperationalMode.DEGRADED
            sub_system_ids = SubSystemId.AMCS
            await self.remote.cmd_setOperationalMode.set_start(
                operationalMode=operational_mode,
                subSystemIds=sub_system_ids,
            )
            assert self.csc.mtdome_com.mock_ctrl.amcs.operational_mode == OperationalMode.DEGRADED

            # Set to NORMAL again.
            operational_mode = OperationalMode.NORMAL
            sub_system_ids = SubSystemId.AMCS
            await self.remote.cmd_setOperationalMode.set_start(
                operationalMode=operational_mode,
                subSystemIds=sub_system_ids,
            )
            assert self.csc.mtdome_com.mock_ctrl.amcs.operational_mode == OperationalMode.NORMAL

            # Set another lower level component to degraded.
            operational_mode = OperationalMode.DEGRADED
            sub_system_ids = SubSystemId.MONCS
            await self.remote.cmd_setOperationalMode.set_start(
                operationalMode=operational_mode,
                subSystemIds=sub_system_ids,
            )
            assert self.csc.mtdome_com.mock_ctrl.moncs.operational_mode == OperationalMode.DEGRADED

            # Set the same, first, lower level component to degraded again.
            # This should not raise an exception.
            operational_mode = OperationalMode.DEGRADED
            sub_system_ids = SubSystemId.AMCS
            await self.remote.cmd_setOperationalMode.set_start(
                operationalMode=operational_mode,
                subSystemIds=sub_system_ids,
            )
            for llc in [
                self.csc.mtdome_com.mock_ctrl.amcs,
                self.csc.mtdome_com.mock_ctrl.moncs,
            ]:
                assert llc.operational_mode == OperationalMode.DEGRADED

            # Set two lower level components to normal.
            operational_mode = OperationalMode.NORMAL
            sub_system_ids = SubSystemId.AMCS | SubSystemId.MONCS
            await self.remote.cmd_setOperationalMode.set_start(
                operationalMode=operational_mode,
                subSystemIds=sub_system_ids,
            )
            for llc in [
                self.csc.mtdome_com.mock_ctrl.amcs,
                self.csc.mtdome_com.mock_ctrl.moncs,
            ]:
                assert llc.operational_mode == OperationalMode.NORMAL

            # Set two lower level components to normal again. This should not
            # raise an exception.
            operational_mode = OperationalMode.NORMAL
            sub_system_ids = SubSystemId.AMCS | SubSystemId.MONCS
            await self.remote.cmd_setOperationalMode.set_start(
                operationalMode=operational_mode,
                subSystemIds=sub_system_ids,
            )
            for llc in [
                self.csc.mtdome_com.mock_ctrl.amcs,
                self.csc.mtdome_com.mock_ctrl.moncs,
            ]:
                assert llc.operational_mode == OperationalMode.NORMAL

            # Set all to degraded
            operational_mode = OperationalMode.DEGRADED
            sub_system_ids = (
                SubSystemId.AMCS
                | SubSystemId.APSCS
                | SubSystemId.LCS
                | SubSystemId.LWSCS
                | SubSystemId.MONCS
                | SubSystemId.THCS
            )
            await self.remote.cmd_setOperationalMode.set_start(
                operationalMode=operational_mode,
                subSystemIds=sub_system_ids,
            )
            for llc in [
                self.csc.mtdome_com.mock_ctrl.amcs,
                self.csc.mtdome_com.mock_ctrl.apscs,
                self.csc.mtdome_com.mock_ctrl.lcs,
                self.csc.mtdome_com.mock_ctrl.lwscs,
                self.csc.mtdome_com.mock_ctrl.moncs,
                self.csc.mtdome_com.mock_ctrl.thcs,
            ]:
                assert llc.operational_mode == OperationalMode.DEGRADED

            # Set all back to normal
            operational_mode = OperationalMode.NORMAL
            sub_system_ids = (
                SubSystemId.AMCS
                | SubSystemId.APSCS
                | SubSystemId.LCS
                | SubSystemId.LWSCS
                | SubSystemId.MONCS
                | SubSystemId.THCS
            )
            await self.remote.cmd_setOperationalMode.set_start(
                operationalMode=operational_mode,
                subSystemIds=sub_system_ids,
            )
            for llc in [
                self.csc.mtdome_com.mock_ctrl.amcs,
                self.csc.mtdome_com.mock_ctrl.apscs,
                self.csc.mtdome_com.mock_ctrl.lcs,
                self.csc.mtdome_com.mock_ctrl.lwscs,
                self.csc.mtdome_com.mock_ctrl.moncs,
                self.csc.mtdome_com.mock_ctrl.thcs,
            ]:
                assert llc.operational_mode == OperationalMode.NORMAL

    async def test_do_setPowerManagementMode(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()

            current_power_management_mode = PowerManagementMode.NO_POWER_MANAGEMENT
            await self.assert_next_sample(
                topic=self.remote.evt_powerManagementMode,
                mode=current_power_management_mode,
            )
            assert self.csc.mtdome_com.power_management_mode == current_power_management_mode

            self.csc.mtdome_com.power_management_handler.command_queue.put_nowait(
                (1, mtdomecom.CommandName.OPEN_SHUTTER)
            )
            new_power_management_mode = PowerManagementMode.OPERATIONS
            await self.remote.cmd_setPowerManagementMode.set_start(mode=new_power_management_mode)
            await self.assert_next_sample(
                topic=self.remote.evt_powerManagementMode,
                mode=new_power_management_mode,
            )
            assert self.csc.mtdome_com.power_management_mode == new_power_management_mode
            assert self.csc.mtdome_com.power_management_handler.command_queue.empty()

            self.csc.mtdome_com.power_management_handler.command_queue.put_nowait(
                (1, mtdomecom.CommandName.OPEN_SHUTTER)
            )
            assert not self.csc.mtdome_com.power_management_handler.command_queue.empty()
            await self.remote.cmd_setPowerManagementMode.set_start(
                mode=PowerManagementMode.NO_POWER_MANAGEMENT
            )
            assert self.csc.summary_state == salobj.State.ENABLED
            assert not self.csc.mtdome_com.power_management_handler.command_queue.empty()

    async def test_slow_network(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()
            self.csc.mtdome_com.mock_ctrl.enable_slow_network = True

            desired_position = 40
            desired_velocity = 0.1
            with pytest.raises(salobj.base.AckTimeoutError):
                await self.remote.cmd_moveAz.set_start(
                    position=desired_position,
                    velocity=desired_velocity,
                    timeout=STD_TIMEOUT,
                )
            data = await self.assert_next_sample(topic=self.remote.evt_azTarget, position=desired_position)
            assert math.isclose(desired_velocity, data.velocity, abs_tol=1e-7)

    async def test_network_interruption(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.assert_next_summary_state(salobj.State.STANDBY)

            await salobj.set_summary_state(remote=self.remote, state=salobj.State.DISABLED)
            await self.assert_next_summary_state(salobj.State.DISABLED)

            await salobj.set_summary_state(remote=self.remote, state=salobj.State.ENABLED)
            await self.assert_next_summary_state(salobj.State.ENABLED)

            self.csc.mtdome_com.mock_ctrl.enable_network_interruption = True

            with pytest.raises(salobj.base.AckTimeoutError):
                await self.remote.cmd_moveAz.set_start(
                    position=0.0,
                    velocity=0.0,
                    timeout=SHORT_TIMEOUT,
                )
            await self.assert_next_summary_state(salobj.State.FAULT)

    async def test_no_connection(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITHOUT_MOCK_CONTROLLER,
        ):
            await self.assert_next_summary_state(salobj.State.STANDBY)
            with pytest.raises(RuntimeError):
                await salobj.set_summary_state(remote=self.remote, state=salobj.State.DISABLED)
            await self.assert_next_summary_state(salobj.State.FAULT)

    async def test_connection_lost(self) -> None:
        with open(CONFIG_DIR / "_init.yaml") as f:
            config = yaml.safe_load(f)

        async with (
            self.create_mock_controller(port=config["csc_port"]) as mock_ctrl,
            self.make_csc(
                initial_state=salobj.State.STANDBY,
                config_dir=CONFIG_DIR,
                simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITHOUT_MOCK_CONTROLLER,
            ),
        ):
            await self.assert_next_summary_state(salobj.State.STANDBY)

            await salobj.set_summary_state(remote=self.remote, state=salobj.State.DISABLED)
            await self.assert_next_summary_state(salobj.State.DISABLED)

            await salobj.set_summary_state(remote=self.remote, state=salobj.State.ENABLED)
            await self.assert_next_summary_state(salobj.State.ENABLED)

            # Now stop the MockController and verify that the CSC goes to FAULT
            # state.
            await mock_ctrl.close()

            await self.remote.cmd_moveAz.set_start(
                position=0.0,
                velocity=0.0,
                timeout=SHORT_TIMEOUT,
            )
            await self.assert_next_summary_state(salobj.State.FAULT, timeout=SHORT_TIMEOUT)

    async def test_connection_lost_with_status(self) -> None:
        with open(CONFIG_DIR / "_init.yaml") as f:
            config = yaml.safe_load(f)

        async with (
            self.create_mock_controller(port=config["csc_port"]) as mock_ctrl,
            self.make_csc(
                initial_state=salobj.State.STANDBY,
                config_dir=CONFIG_DIR,
                simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITHOUT_MOCK_CONTROLLER,
            ),
        ):
            await self.assert_next_summary_state(salobj.State.STANDBY)
            self.csc.start_periodic_tasks = True
            self.csc.set_mtdomecom_to_none = False

            await salobj.set_summary_state(remote=self.remote, state=salobj.State.DISABLED)
            await self.assert_next_summary_state(salobj.State.DISABLED)
            assert self.csc.mtdome_com is not None
            assert self.csc.mtdome_com.connected
            assert len(self.csc.mtdome_com.periodic_tasks) != 0

            await salobj.set_summary_state(remote=self.remote, state=salobj.State.ENABLED)
            await self.assert_next_summary_state(salobj.State.ENABLED)

            # Now stop the MockController and verify that the CSC goes to FAULT
            # state.
            await mock_ctrl.close()

            await self.csc.mtdome_com.status_amcs()
            await asyncio.sleep(1.0)

            await self.assert_next_summary_state(salobj.State.FAULT, timeout=SHORT_TIMEOUT)
            assert self.csc.mtdome_com is not None
            assert not self.csc.mtdome_com.connected
            assert len(self.csc.mtdome_com.periodic_tasks) == 0

    async def test_no_repeating_operational_mode_events(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.assert_next_summary_state(salobj.State.STANDBY)

            self.csc.start_periodic_tasks = True

            await salobj.set_summary_state(remote=self.remote, state=salobj.State.DISABLED)
            await self.assert_next_summary_state(salobj.State.DISABLED)

            await salobj.set_summary_state(remote=self.remote, state=salobj.State.ENABLED)
            await self.assert_next_summary_state(salobj.State.ENABLED)

            subsystem_ids = [
                SubSystemId.AMCS,
                SubSystemId.APSCS,
                SubSystemId.CSCS,
                SubSystemId.LCS,
                SubSystemId.LWSCS,
                SubSystemId.THCS,
            ]
            await self.assert_operational_mode_event(subsystem_ids)
            await self.assert_no_repeated_operational_mode_events()

            operational_mode = OperationalMode.DEGRADED
            sub_system_ids = SubSystemId.AMCS
            await self.remote.cmd_setOperationalMode.set_start(
                operationalMode=operational_mode,
                subSystemIds=sub_system_ids,
            )
            subsystem_ids = [SubSystemId.AMCS]
            await self.assert_operational_mode_event(subsystem_ids)
            await self.assert_no_repeated_operational_mode_events()

            await salobj.set_summary_state(remote=self.remote, state=salobj.State.DISABLED)
            await self.assert_next_summary_state(salobj.State.DISABLED)

            await salobj.set_summary_state(remote=self.remote, state=salobj.State.STANDBY)
            await self.assert_next_summary_state(salobj.State.STANDBY)

    async def assert_operational_mode_event(self, subsystem_ids: list[SubSystemId]) -> None:
        """Assert that operational mode events for the provided SubSystemIds
        are emitted.

        Parameters
        ----------
        subsystem_ids : list[SubSystemId]
            The SubSystemId of the subsystems to check.
        """
        for subsystem_id in subsystem_ids:
            await self.assert_next_sample(
                topic=self.remote.evt_operationalMode,
                timeout=SHORT_TIMEOUT,
                subSystemId=subsystem_id.value,
            )

    async def assert_no_repeated_operational_mode_events(self) -> None:
        """Assert that NO operational mode events for any of the subsystems
        are emitted."""
        for subsystem_id in [
            SubSystemId.AMCS,
            SubSystemId.APSCS,
            SubSystemId.CSCS,
            SubSystemId.LCS,
            SubSystemId.LWSCS,
            SubSystemId.MONCS,
            SubSystemId.THCS,
        ]:
            with pytest.raises(TimeoutError):
                await self.assert_next_sample(
                    topic=self.remote.evt_operationalMode,
                    timeout=SHORT_TIMEOUT,
                    subSystemId=subsystem_id.value,
                )

    async def test_communication_error(self) -> None:
        for command, event in {
            "status_lwscs": "evt_elEnabled",
            "status_apscs": "evt_shutterEnabled",
            "status_lcs": "evt_louversEnabled",
        }.items():
            async with self.make_csc(
                initial_state=salobj.State.STANDBY,
                config_dir=CONFIG_DIR,
                simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
            ):
                await self.set_csc_to_enabled()
                self.csc.mtdome_com.mock_ctrl.communication_error = True

                # Set the TAI time in the mock controller for easier control.
                self.csc.mtdome_com.mock_ctrl.current_tai = 65000000

                try:
                    func = getattr(self.csc.mtdome_com, command)
                    await func()
                except ValueError:
                    # This error is expected.
                    pass

                topic = getattr(self.remote, event)
                data = await self.assert_next_sample(
                    topic=topic,
                    state=EnabledState.FAULT,
                    timeout=SHORT_TIMEOUT,
                )
                assert "was not received by the rotating part." in data.faultCode

        # Set up a new CSC so the events get sent.
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()
            self.csc.mtdome_com.mock_ctrl.communication_error = True

            # Set the TAI time in the mock controller for easier control.
            self.csc.mtdome_com.mock_ctrl.current_tai = 65000000

            await self.remote.cmd_openShutter.set_start()
            data = await self.assert_next_sample(
                topic=self.remote.evt_shutterEnabled,
                state=EnabledState.FAULT,
                timeout=SHORT_TIMEOUT,
            )
            assert "was not received by the rotating part." in data.faultCode

    @patch("lsst.ts.mtdomecom.mtdome_com._TIMEOUT", 3.0)
    async def test_timeout_error(self) -> None:
        # Run twice, each time with a different command.
        for run_id in [1, 2]:
            async with self.make_csc(
                initial_state=salobj.State.STANDBY,
                config_dir=CONFIG_DIR,
                simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
            ):
                await self.set_csc_to_enabled()
                for state in [
                    sal_enums.State.STANDBY,
                    sal_enums.State.DISABLED,
                    sal_enums.State.ENABLED,
                ]:
                    await self.assert_next_sample(
                        topic=self.remote.evt_summaryState,
                        summaryState=state,
                        timeout=SHORT_TIMEOUT,
                    )
                self.csc.mtdome_com.mock_ctrl.timeout_error = True

                # Set the TAI time in the mock controller for easier control.
                self.csc.mtdome_com.mock_ctrl.current_tai = 65000000

                # Run a different command depending on the run_id.
                if run_id == 1:
                    await self.csc.mtdome_com.status_amcs()
                else:
                    await self.remote.cmd_park.set_start()
                await self.assert_next_sample(
                    topic=self.remote.evt_summaryState,
                    summaryState=sal_enums.State.FAULT,
                    timeout=STD_TIMEOUT,
                )

    async def test_thermal_schema(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled()
            await self.csc.mtdome_com.status_amcs()
            await self.csc.mtdome_com.status_thcs()

            amcs_status = self.csc.mtdome_com.lower_level_status["AMCS"]
            thcs_status = self.csc.mtdome_com.lower_level_status["ThCS"]

            assert "driveTemperature" not in amcs_status
            assert "temperature" not in thcs_status
            assert "driveTemperature" in thcs_status
            assert "motorCoilTemperature" in thcs_status
            assert "cabinetTemperature" in thcs_status

    async def test_louvers_enabled(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await salobj.set_summary_state(remote=self.remote, state=salobj.State.ENABLED)

            with open(CONFIG_DIR / "louvers_enabled.yaml") as config_file:  # type: ignore
                config_data = yaml.safe_load(config_file)
                assert len(config_data["louvers_enabled"]) == len(self.csc.mtdome_com.louvers_enabled)

            await self.validate_louvers_state(expected_state=MotionState.ENABLED)

            await self.csc.mtdome_com.status_lcs()
            await self.validate_louvers_state(expected_state=MotionState.STOPPED_BRAKED)

        with patch("lsst.ts.mtdomecom.mtdome_com.LOUVERS_ENABLED_FILENAME", "le.yaml"):
            async with self.make_csc(
                initial_state=salobj.State.STANDBY,
                config_dir=CONFIG_DIR,
                simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
            ):
                await salobj.set_summary_state(remote=self.remote, state=salobj.State.ENABLED)
                assert len(self.csc.mtdome_com.louvers_enabled) == 0
                await self.validate_louvers_state()

    async def validate_louvers_state(self, expected_state: MotionState | None = None) -> None:
        data = await self.assert_next_sample(topic=self.remote.evt_louversMotion)
        louvers_enabled = self.csc.mtdome_com.louvers_enabled
        for i in range(mtdomecom.LCS_NUM_LOUVERS):
            louver = Louver(i + 1)
            if louver in louvers_enabled:
                assert expected_state is not None
                assert data.state[i] == expected_state.value
            else:
                assert data.state[i] == MotionState.DISABLED.value

    async def test_brakes_engaged_bitmask(self) -> None:
        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            for brake in Brake:
                self.csc.brakes_engaged_bitmask = self.csc.brakes_engaged_bitmask | (1 << brake.value)
            await salobj.set_summary_state(remote=self.remote, state=salobj.State.ENABLED)
            data = await self.assert_next_sample(topic=self.remote.evt_brakesEngaged)
            assert data.brakes == str(self.csc.brakes_engaged_bitmask)

    async def test_bin_script(self) -> None:
        await self.check_bin_script(name="MTDome", index=None, exe_name="run_mtdome")

    async def test_do_park_unpark_louvers(self) -> None:
        # TODO SSW-3357 Remove backward compatibility.
        if "cmd_parkLouvers" not in ci.topics:
            return

        louver_id = 11
        target_position = 1

        async with self.make_csc(
            initial_state=salobj.State.STANDBY,
            config_dir=CONFIG_DIR,
            simulation_mode=mtdomecom.ValidSimulationMode.SIMULATION_WITH_MOCK_CONTROLLER,
        ):
            await self.set_csc_to_enabled(set_mock_determine_time=False)

            await self.csc.mtdome_com.status_lcs()
            lcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.LCS.value]
            assert lcs_status["status"]["status"][louver_id] == mtdomecom.InternalMotionState.STATIONARY.name

            desired_position = [-1.0] * mtdomecom.LCS_NUM_LOUVERS
            desired_position[louver_id] = target_position
            await self.remote.cmd_parkLouvers.set_start(position=desired_position, timeout=STD_TIMEOUT)
            await self.assert_command_replied(cmd=mtdomecom.CommandName.SET_LOUVERS)

            num_status_requests = 0
            while lcs_status["status"]["status"][louver_id] != MotionState.MOTOR_POWER_OFF.name:
                num_status_requests += 1

                # Much less than 50 steps are needed to reach the
                # MOTOR_POWER_OFF state so abort if many more iterations are
                # needed.
                if num_status_requests > 50:
                    self.fail("Louver motion stuck in a loop. Aborting.")

                await self.csc.mtdome_com.status_lcs()
                lcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.LCS.value]

            await self.csc.mtdome_com.status_lcs()
            lcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.LCS.value]
            assert lcs_status["status"]["status"][louver_id] == MotionState.PARKED.name

            # Make sure that EAS cannot park louvers.
            with pytest.raises(salobj.AckError):
                self.remote.cmd_parkLouvers.salinfo.identity = "EAS"
                await self.remote.cmd_parkLouvers.set_start(position=desired_position, timeout=STD_TIMEOUT)

            # Make sure that EAS cannot command parked louvers.
            with pytest.raises(salobj.AckError):
                self.remote.cmd_parkLouvers.salinfo.identity = "EAS"
                await self.remote.cmd_setLouvers.set_start(position=desired_position, timeout=STD_TIMEOUT)

            desired_unpark = [False] * mtdomecom.LCS_NUM_LOUVERS
            desired_unpark[11] = True

            with pytest.raises(salobj.AckError):
                self.remote.cmd_parkLouvers.salinfo.identity = "EAS"
                await self.remote.cmd_unparkLouvers.set_start(unpark=desired_unpark, timeout=STD_TIMEOUT)

            self.remote.cmd_parkLouvers.salinfo.identity = "MTDome"
            await self.remote.cmd_unparkLouvers.set_start(unpark=desired_unpark, timeout=STD_TIMEOUT)

            await self.csc.mtdome_com.status_lcs()
            lcs_status = self.csc.mtdome_com.lower_level_status[mtdomecom.LlcName.LCS.value]
            assert lcs_status["status"]["status"][louver_id] == mtdomecom.InternalMotionState.STATIONARY.name
