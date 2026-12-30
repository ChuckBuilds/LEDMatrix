# Prepare the SD card

Put Raspberry Pi OS on a Micro-SD card, with SSH turned on, so the Pi is ready for the
[installer](../README.md#install).

> [!IMPORTANT]
> It is required to use the **NEW** Raspberry Pi Imager tool. If your tool doesn't look like my screenshots, be sure to update it.

1. Create RPI Image on a Micro-SD card (I use whatever I have laying around, size is not too important, but I would use 16GB or more) using [Raspberry Pi Imager](https://www.raspberrypi.com/software/)

2. Choose your Raspberry Pi (3B+ in my case)

<img width="512" height="361" alt="Step 1 rpi" src="https://github.com/user-attachments/assets/4d42961c-97f3-46d6-8e3f-b4ac04615ec7" />

3. For Operating System (OS), choose "Other"

<img width="512" height="361" alt="Step 2 Other " src="https://github.com/user-attachments/assets/166a22e8-8067-48df-9f80-50c91f573356" />

4. Then choose Raspberry Pi OS (64-bit) Lite (Trixie). Bookworm Lite (listed as Legacy) also works; see [Operating system](HARDWARE.md#operating-system)

<img width="512" height="361" alt="Step 4 Trixie Lite 64" src="https://github.com/user-attachments/assets/3b8590ce-b810-4dfe-9253-26e0d4f8ed1e" />

5. For Storage, choose your micro-sd card

> [!IMPORTANT]
> Make sure it's the correct drive! Data will be erased!

<img width="512" height="361" alt="Step 5 Select storage" src="https://github.com/user-attachments/assets/d2840c6b-2a07-45a4-bfd4-2a73ee790e87" />

6. Choose the hostname of the device. This will be often used to access the web-ui and will be the name of the device on your network. I recommend "ledpi".

<img width="512" height="361" alt="Step 6 name storage" src="https://github.com/user-attachments/assets/e782ef1e-49c6-4483-9791-96f34c27235d" />

7. Choose your timezone and keyboard layout.

<img width="512" height="361" alt="Step 7 Choose Timezone" src="https://github.com/user-attachments/assets/6cf38b5a-ec72-42af-93b8-e6f5b0874fa6" />

8. Set your username and password. Remember both: you log in to the Raspberry Pi over SSH with them.

<img width="512" height="361" alt="Step 8 set password for root" src="https://github.com/user-attachments/assets/5a3f9eb2-b2fd-4db3-8c51-490fff091fd4" />

9. (Optional) Choose your Wi-fi network and enter wifi password. This can be changed in the future. This is also optional if you are going to connect it via Ethernet.

<img width="512" height="361" alt="Step 9 choose network" src="https://github.com/user-attachments/assets/0ac9c69b-d29c-454f-a6ed-ffdaa778729d" />

10. Enable SSH and opt for "Use Password Authentication". You can use public key auth if you know how but for the sake of new folks, let's use the password that you chose in step 8.

<img width="512" height="361" alt="Step 10 enable Ssh and choose password authentication" src="https://github.com/user-attachments/assets/a2df9994-8be5-4785-9f4c-a2888edb5c78" />

11. Disable Raspberry Pi Connect. It's a VPN / Remote Connection tool built into Raspberry Pi, it seems like there might be a subscription? Not sure but I am not using it.

<img width="512" height="361" alt="step 11 disable RPI connect" src="https://github.com/user-attachments/assets/63808069-b620-49db-a102-76e2b75ad055" />

12. Double check your settings then confirm by clicking "Write".

<img width="512" height="361" alt="step 12 write to disk" src="https://github.com/user-attachments/assets/77a0d193-2953-4c52-971c-3069f55ac70e" />

13. Final warning to be SURE that you have the correct micro-sd card inserted and selected as all data on the drive will be erased.

<img width="512" height="361" alt="Step 13 be very sure you are using the right drive" src="https://github.com/user-attachments/assets/9a46447e-3be6-4838-9114-27415869a3c6" />

You're done with preparing the Operating System. Once the Raspberry Pi Imager has finished writing to the micro-sd card it will let you know it is safe to eject. Eject the micro-sd card and put it into the Raspberry Pi. **Leave the power off until the panels are connected.**

Next: [connect the panels](GETTING_STARTED.md#3-connect-the-panels), then [connect to the Pi and install LEDMatrix](GETTING_STARTED.md#4-power-on-and-connect).
