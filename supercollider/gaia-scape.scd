// Gaiascapes SuperCollider receiver.
// Python sends /gaia/cue to UDP 57130 by default.
(
var oscPort = 57130;
var audioDevice = "GAIA_SCAPE_AUDIO_DEVICE".getenv;

thisProcess.openUDPPort(oscPort);
s.options.memSize = 65536;
s.options.numInputBusChannels = 0;

if(audioDevice.notNil and: { audioDevice.size > 0 }, {
    // Use the selected output-only device for both sides of CoreAudio setup.
    // Otherwise CoreAudio opens the system-default microphone even with zero
    // input buses, which forces Bluetooth headsets into their 16 kHz call mode.
    s.options.inDevice = audioDevice;
    s.options.outDevice = audioDevice;
    ("Gaiascapes selected audio output: " ++ audioDevice).postln;
});

s.waitForBoot({
~gaiaLayers = IdentityDictionary.new;

SynthDef(\volcanicEruption, {
    |out=0, freq=82.4, amp=0.3, duration=8, pan=0|
    var life = duration.clip(3, 12);
    var envelope = EnvGen.kr(Env(
        [0, 1, 0.55, 0], [0.18, life * 0.36, life * 0.64 - 0.18], [-3, -2, -4]
    ), doneAction: Done.freeSelf);
    var vent = LFNoise1.kr(5.7).range(0.5, 1);
    var rumble = LPF.ar(BrownNoise.ar, 162);
    var pressure = RLPF.ar(PinkNoise.ar, (freq * 2).clip(100, 300) * vent, 0.48);
    var ash = BPF.ar(WhiteNoise.ar, 1150, 0.8)
        * LFNoise1.kr(10).range(0.08, 0.38);
    var signal = HPF.ar((rumble * 0.56) + (pressure * vent * 0.48)
        + (ash * 0.8), 28);
    Out.ar(out, Pan2.ar(signal.softclip * envelope * amp * 0.7, pan)
        * NamedControl.kr(\volumeGain, 1, 0.03));
}).add;

SynthDef(\earthquake, {
    |out=0, freq=110, amp=0.35, duration=0.8, pan=0, depth=10, strength=0.5|
    var life, releaseTime, rumbleFreq, pWaveDelay, surfaceRate;
    var envelope, pWaveEnvelope, sWaveEnvelope, surfaceMotion, bodyMotion;
    var pWave, groundTone, subharmonic, lowFriction, signal, outputSignal;
    life = duration.clip(1.4, 8);
    releaseTime = (life * 0.34).clip(0.5, 2.1);
    rumbleFreq = ((freq * 0.25).clip(26, 52)
        * depth.clip(0, 700).linexp(0, 700, 1, 0.62)).clip(22, 52);
    pWaveDelay = depth.clip(0, 700).linlin(0, 700, 0.16, 0.5);
    surfaceRate = (1.15 + (strength * 0.8)).clip(1.15, 1.95);
    envelope = EnvGen.kr(
        Env.linen(0.09, (life - releaseTime - 0.09).max(0.05), releaseTime, curve: -3),
        doneAction: Done.freeSelf
    );
    pWaveEnvelope = EnvGen.kr(
        Env([0, 1, 0.3, 0], [0.025, pWaveDelay + 0.1, 0.45], [-4, -3, -5])
    );
    sWaveEnvelope = EnvGen.kr(
        Env([0, 0, 1, 0.76, 0], [
            pWaveDelay,
            0.12,
            ((life - pWaveDelay) * 0.42).max(0.1),
            ((life - pWaveDelay) * 0.48).max(0.1)
        ], [-4, -2, -1, -4])
    );
    // A restrained P-wave arrives first; the slower, nearly periodic S-wave
    // creates ground heave instead of thunder's irregular rolling motion.
    surfaceMotion = SinOsc.kr(surfaceRate, Rand(0, 6.283)).range(0.3, 1).squared;
    bodyMotion = LFNoise1.kr(2.1 + (strength * 1.4)).range(0.7, 1);
    pWave = SinOsc.ar(
        (rumbleFreq * [2.2, 3.4]).clip(50, 145),
        0,
        [0.34, 0.2]
    ).sum
        * pWaveEnvelope * (0.35 + (strength * 0.45));
    groundTone = SinOsc.ar(
        rumbleFreq * [1, 1.006, 2.03],
        0,
        [0.42, 0.3, 0.2]
    ).sum
        * ((surfaceMotion * 0.72) + (bodyMotion * 0.28)) * sWaveEnvelope;
    subharmonic = SinOsc.ar((rumbleFreq * 0.5).max(18), 0, 0.34 + (strength * 0.2))
        * surfaceMotion * sWaveEnvelope;
    lowFriction = RLPF.ar(BrownNoise.ar(0.55),
        LFNoise1.kr(0.3).exprange(55, 125), 0.3, 0.38)
        * bodyMotion * sWaveEnvelope;
    signal = ((pWave + groundTone + subharmonic + lowFriction) * 0.78).tanh;
    outputSignal = LeakDC.ar(signal) * envelope * amp * 3.75;
    Out.ar(out, Limiter.ar(Pan2.ar(outputSignal, pan), 0.86, 0.008) * NamedControl.kr(\volumeGain, 1, 0.03));
}).add;

SynthDef(\seismicBells, {
    |out=0, freq=110, amp=0.35, duration=0.8, pan=0, depth=10, strength=0.5|
    var envelope, shimmer, lowBell;
    envelope = EnvGen.kr(Env.perc(0.004, duration.clip(0.18, 1.78) * 2.4, curve: -5), doneAction: Done.freeSelf);
    shimmer = SinOsc.ar(freq * [1, 1.507, 2.013], 0, [0.5, 0.25, 0.12]).sum;
    lowBell = SinOsc.ar((freq * 0.5).max(28), 0, 0.24 + (strength * 0.12));
    Out.ar(out, Pan2.ar((shimmer + lowBell) * envelope * amp, pan) * NamedControl.kr(\volumeGain, 1, 0.03));
}).add;

SynthDef(\testTone, {
    |out=0, amp=0.35, duration=2.4, pan=0|
    var envelope, signal;
    envelope = EnvGen.kr(
        Env.linen(0.03, (duration - 0.08).max(0.1), 0.05),
        doneAction: Done.freeSelf
    );
    signal = SinOsc.ar(440, 0, amp * 0.3) * envelope;
    Out.ar(out, Limiter.ar(Pan2.ar(signal, pan), 0.25, 0.005) * NamedControl.kr(\volumeGain, 1, 0.03));
}).add;

SynthDef(\lightningGlass, {
    |out=0, freq=110, amp=0.35, duration=1.2, pan=0, depth=10, strength=0.5|
    var crackEnvelope, glassEnvelope, pitchContour, crack, shimmer, sparkle, lowPulse, signal;
    crackEnvelope = EnvGen.kr(Env.perc(0.001, 0.07, curve: -8));
    glassEnvelope = EnvGen.kr(
        Env.perc(0.003, duration.clip(0.4, 2.8), curve: -6),
        doneAction: Done.freeSelf
    );
    pitchContour = XLine.kr(
        freq * Rand(1.28, 1.52),
        freq * Rand(0.94, 1.08),
        duration.clip(0.35, 1.4)
    );
    crack = BPF.ar(
        WhiteNoise.ar,
        (pitchContour * 30).clip(1800, 9000),
        0.45,
        0.65
    ) * crackEnvelope;
    shimmer = SinOsc.ar(
        pitchContour * [1, 1.333, 1.618, 2.414] * [0.997, 1.011, 0.989, 1.019],
        0,
        [0.42, 0.26, 0.15, 0.08]
    ).sum;
    sparkle = Ringz.ar(
        Dust2.ar(8 + (strength * 28), 0.018),
        pitchContour * [2.7, 3.9],
        [0.055, 0.085]
    ).sum;
    lowPulse = SinOsc.ar((pitchContour * 0.5).max(42), 0, 0.09 * strength);
    signal = crack + ((shimmer + sparkle + lowPulse) * glassEnvelope);
    Out.ar(out, Pan2.ar(signal.tanh * amp * 0.52, pan) * NamedControl.kr(\volumeGain, 1, 0.03));
}).add;

SynthDef(\naturalThunder, {
    |out=0, freq=110, amp=0.35, duration=1.2, pan=0, depth=10, strength=0.5|
    var life, rumbleEnvelope, rumbleMotion;
    var rumble, deepBody, reflectionEnvelopeA, reflectionEnvelopeB;
    var reflectionA, reflectionB, reflections, drySignal, signal;
    life = duration.clip(0.45, 2.4) * (1.15 + (strength * 1.65));
    // crackEnvelope = EnvGen.ar(
    //     Env([0, 1, 0.52, 0], [0.001, 0.018, 0.15], [-8, -3, -6])
    // );
    // crackSource = WhiteNoise.ar(0.85) + Dust2.ar(38 + (strength * 54), 0.24);
    // crack = Mix(BPF.ar(
    //     crackSource,
    //     [Rand(170, 310), Rand(420, 720), Rand(850, 1500), Rand(1900, 3600)],
    //     [0.72, 0.52, 0.38, 0.26],
    //     [0.46, 0.36, 0.25, 0.14]
    // )) * crackEnvelope;
    rumbleEnvelope = EnvGen.kr(
        Env([0, 1, 0.72, 0], [0.018, life * 0.32, life * 0.68], [-2, -1, -4]),
        doneAction: Done.freeSelf
    );
    rumbleMotion = LFNoise1.kr(Rand(3.0, 6.5)).range(0.28, 1).squared;
    rumble = RLPF.ar(
        BrownNoise.ar(0.9),
        LFNoise1.kr(Rand(0.35, 0.9)).exprange(85, 360),
        0.48
    ) * rumbleMotion * rumbleEnvelope * (0.12 + (strength.squared * 0.62));
    deepBody = LPF.ar(
        HPF.ar(BrownNoise.ar(0.8), 45),
        145 + (strength * 65)
    ) * rumbleEnvelope * strength.squared * 0.72;
    reflectionEnvelopeA = EnvGen.kr(Env(
        [0, 0, 1, 0],
        [Rand(0.055, 0.19), 0.006, life * 0.24],
        [-4, -8, -5]
    ));
    reflectionEnvelopeB = EnvGen.kr(Env(
        [0, 0, 1, 0],
        [Rand(0.16, 0.34), 0.008, life * 0.31],
        [-4, -8, -5]
    ));
    reflectionA = BPF.ar(
        PinkNoise.ar(0.48),
        Rand(250, 520),
        0.68
    ) * reflectionEnvelopeA * strength;
    reflectionB = BPF.ar(
        BrownNoise.ar(0.52),
        Rand(115, 290),
        0.74
    ) * reflectionEnvelopeB * strength;
    reflections = Pan2.ar(reflectionA, (pan - 0.24).clip(-1, 1));
    reflections = reflections + Pan2.ar(reflectionB, (pan + 0.28).clip(-1, 1));
    reflections = reflections * 0.3;
    drySignal = Pan2.ar(rumble + deepBody, pan);
    signal = LeakDC.ar(drySignal + reflections) * amp * 0.92;
    signal = Compander.ar(signal, signal, 0.42, 1, 0.34, 0.002, 0.22);
    Out.ar(out, Limiter.ar(signal, 0.82, 0.005) * NamedControl.kr(\volumeGain, 1, 0.03));
}).add;

SynthDef(\tectonicDrone, {
    |out=0, freq=110, amp=0.35, duration=0.8, pan=0, depth=10, strength=0.5|
    var envelope, drift, rumble;
    envelope = EnvGen.kr(Env.linen(0.08, duration.max(0.4), 0.7, curve: -3), doneAction: Done.freeSelf);
    drift = VarSaw.ar(freq * [0.25, 0.251], 0, 0.22, 0.16).sum;
    rumble = RLPF.ar(BrownNoise.ar(0.42), (freq * 1.7).clip(45, 420), 0.28 + (strength * 0.2));
    Out.ar(out, Pan2.ar((drift + rumble) * envelope * amp, pan) * NamedControl.kr(\volumeGain, 1, 0.03));
}).add;

SynthDef(\oceanSwell, {
    |out=0, freq=110, amp=0.35, duration=0.8, pan=0, depth=10, strength=0.5|
    var envelope, surge, foam, undertow;
    envelope = EnvGen.kr(Env.linen(0.75, (duration - 1.5).max(0.4), 0.75, curve: -2), doneAction: Done.freeSelf);
    surge = RLPF.ar(PinkNoise.ar(0.7), (freq * 3).clip(180, 900), 0.22 + (strength * 0.18));
    foam = BPF.ar(WhiteNoise.ar(0.22), (freq * 8).clip(700, 3200), 0.5);
    undertow = SinOsc.ar((freq * 0.5).clip(45, 130), 0, 0.22);
    Out.ar(out, Pan2.ar((surge + foam + undertow) * envelope * amp, pan) * NamedControl.kr(\volumeGain, 1, 0.03));
}).add;

SynthDef(\oceanSwellLayer, {
    |out=0, freq=110, amp=0.24, pan=0, depth=10, strength=0.5,
        transition=6, gate=1, release=3|
    var smoothFreq, smoothAmp, smoothPan, smoothStrength, swellPeriod;
    var swellCycle, envelope, surge, foam, undertow, signal;
    smoothFreq = Lag.kr(freq, transition.clip(1, 30));
    smoothAmp = Lag.kr(amp, transition.clip(1, 30));
    smoothPan = Lag.kr(pan, transition.clip(1, 30));
    smoothStrength = Lag.kr(strength, transition.clip(1, 30));
    swellPeriod = Lag.kr(depth.clip(4, 24), transition.clip(1, 30));
    swellCycle = LFTri.kr(swellPeriod.reciprocal, 3).range(0.22, 1).squared;
    envelope = EnvGen.kr(Env.asr(2.5, 1, release.max(1)), gate, doneAction: Done.freeSelf);
    surge = RLPF.ar(
        PinkNoise.ar(0.68),
        (smoothFreq * 3).clip(180, 900),
        0.2 + (smoothStrength * 0.2)
    ) * (0.38 + (swellCycle * 0.62));
    foam = BPF.ar(
        WhiteNoise.ar(0.2),
        (smoothFreq * 8).clip(700, 3200),
        0.5
    ) * swellCycle;
    undertow = SinOsc.ar((smoothFreq * 0.5).clip(45, 130), 0, 0.2);
    signal = (surge + foam + undertow) * envelope * smoothAmp;
    Out.ar(out, Pan2.ar(signal, smoothPan) * NamedControl.kr(\volumeGain, 1, 0.03));
}).add;

SynthDef(\tidalBell, {
    |out=0, freq=110, amp=0.35, duration=0.8, pan=0, depth=10, strength=0.5|
    var envelope, bell;
    envelope = EnvGen.kr(Env.perc(0.08, (duration - 0.08).max(1.0), curve: -4), doneAction: Done.freeSelf);
    bell = SinOsc.ar(freq * [0.5, 1, 1.498, 2.01], 0, [0.28, 0.36, 0.17, 0.08]).sum;
    Out.ar(out, Pan2.ar(bell * envelope * amp, pan) * NamedControl.kr(\volumeGain, 1, 0.03));
}).add;

SynthDef(\stormPotential, {
    |out=0, freq=110, amp=0.35, duration=0.8, pan=0, depth=10, strength=0.5|
    var envelope, rainDensity, wash, drops, roofTone, distantBody, signal;
    envelope = EnvGen.kr(Env.linen(0.75, (duration - 1.5).max(0.4), 0.75, curve: -3), doneAction: Done.freeSelf);
    rainDensity = 12 + (strength * 95);
    wash = BPF.ar(PinkNoise.ar(0.55), 1700 + (strength * 2600), 0.7, 0.42);
    drops = Ringz.ar(
        Dust2.ar(rainDensity, 0.035 + (strength * 0.035)),
        [2400, 3600, 5200, 7100],
        [0.035, 0.028, 0.022, 0.017],
        [0.32, 0.24, 0.16, 0.1]
    ).sum;
    roofTone = HPF.ar(WhiteNoise.ar(0.11), 4800) * LFNoise2.kr(3.5).range(0.25, 1);
    distantBody = RLPF.ar(BrownNoise.ar(0.18), (freq * 2).clip(90, 320), 0.35);
    signal = (wash + drops + roofTone + distantBody) * envelope * amp;
    Out.ar(out, Pan2.ar(signal, pan) * NamedControl.kr(\volumeGain, 1, 0.03));
}).add;

SynthDef(\stormRainLayer, {
    |out=0, freq=110, amp=0.22, pan=0, depth=30, strength=0.5,
        transition=6, gate=1, release=3|
    var smoothFreq, smoothAmp, smoothPan, smoothStrength, rainDensity;
    var envelope, wash, drops, surface, distantBody, signal;
    smoothFreq = Lag.kr(freq, transition.clip(1, 30));
    smoothAmp = Lag.kr(amp, transition.clip(1, 30));
    smoothPan = Lag.kr(pan, transition.clip(1, 30));
    smoothStrength = Lag.kr(strength, transition.clip(1, 30));
    rainDensity = 10 + (smoothStrength * 110);
    envelope = EnvGen.kr(Env.asr(2.5, 1, release.max(1)), gate, doneAction: Done.freeSelf);
    wash = BPF.ar(
        PinkNoise.ar(0.58),
        1500 + (smoothStrength * 3000),
        0.72,
        0.38 + (smoothStrength * 0.18)
    );
    drops = Ringz.ar(
        Dust2.ar(rainDensity, 0.03 + (smoothStrength * 0.04)),
        [2300, 3400, 4900, 6800],
        [0.038, 0.03, 0.023, 0.018],
        [0.32, 0.24, 0.16, 0.1]
    ).sum;
    surface = HPF.ar(WhiteNoise.ar(0.1), 4600) * LFNoise2.kr(3.2).range(0.2, 1);
    distantBody = RLPF.ar(BrownNoise.ar(0.2), (smoothFreq * 2).clip(90, 340), 0.36);
    signal = (wash + drops + surface + distantBody) * envelope * smoothAmp;
    Out.ar(out, Pan2.ar(signal, smoothPan) * NamedControl.kr(\volumeGain, 1, 0.03));
}).add;

// Copy completed 512-frame stereo blocks from a ring buffer. The audio-rate
// writer never waits for the language process or network listeners.
SynthDef(\gaiaAudioOutput, { |inbus| Out.ar(0, In.ar(inbus, 2)) }).add;
SynthDef(\gaiaAudioTap, { |buffer, inbus|
    var phase = Phasor.ar(0, 1, 0, 32768);
    var block = A2K.kr(phase).div(512);
    var ready = Changed.kr(block);
    BufWr.ar(In.ar(inbus, 2), buffer, phase);
    SendReply.kr(ready, '/gaia/audio/block', [
        (block + 63) % 64, PulseCount.kr(ready)
    ]);
}).add;

    s.sync;
    // Static groups let Save adjust active voices independently, including
    // duplicate instruments in different slots. New cues carry their own gain.
    ~gaiaMixBus = Bus.audio(s, 2);
    ~gaiaVolumeGroups = IdentityDictionary.new;
    [\background, \event_1, \event_2, \event_3, \preview].do({ |channel|
        ~gaiaVolumeGroups[channel] = Group.tail(s);
    });
    ~gaiaAudioOutput = Synth.tail(s, \gaiaAudioOutput, [\inbus, ~gaiaMixBus]);
    ~gaiaAudioToken = nil;
    ~gaiaAudioStop = {
        if(~gaiaAudioTap.notNil, { ~gaiaAudioTap.free; ~gaiaAudioTap = nil });
        if(~gaiaAudioBuffer.notNil, { ~gaiaAudioBuffer.free; ~gaiaAudioBuffer = nil });
        ~gaiaAudioToken = nil;
        ~gaiaAudioPending = IdentityDictionary.new;
    };
    OSCdef(\gaiaAudioStart, { |msg, time, addr|
        var token = msg[1].asString;
        var port = msg[2].asInteger;
        if((addr.ip == "127.0.0.1") and: { port > 0 and: { port < 65536 } }, {
            ~gaiaAudioLease = Main.elapsedTime;
            if(~gaiaAudioToken != token, {
                ~gaiaAudioStop.value;
                ~gaiaAudioToken = token;
                ~gaiaAudioTarget = NetAddr("127.0.0.1", port);
                fork {
                    var buffer = Buffer.alloc(s, 32768, 2);
                    s.sync;
                    if(~gaiaAudioToken == token, {
                        ~gaiaAudioBuffer = buffer;
                        ~gaiaAudioTap = Synth.tail(s, \gaiaAudioTap, [\buffer, buffer, \inbus, ~gaiaMixBus]);
                    }, { buffer.free });
                };
            });
        });
    }, '/gaia/audio/start', recvPort: oscPort);
    OSCdef(\gaiaAudioStopRequest, { |msg, time, addr|
        if((addr.ip == "127.0.0.1") and: { msg[1].asString == ~gaiaAudioToken }, {
            ~gaiaAudioStop.value;
        });
    }, '/gaia/audio/stop', recvPort: oscPort);
    OSCdef(\gaiaAudioBlock, { |msg|
        var index = msg[3].asInteger * 1024;
        if(~gaiaAudioTap.notNil and: { msg[1] == ~gaiaAudioTap.nodeID }, {
            ~gaiaAudioPending[index] = msg[4].asInteger - 1;
            s.sendMsg('/b_getn', ~gaiaAudioBuffer.bufnum, index, 1024);
        });
    }, '/gaia/audio/block', s.addr);
    OSCdef(\gaiaAudioSamples, { |msg|
        var sequence;
        if(~gaiaAudioBuffer.notNil and: { msg[1] == ~gaiaAudioBuffer.bufnum }, {
            sequence = ~gaiaAudioPending.removeAt(msg[2].asInteger);
            if(sequence.notNil and: { msg[3] == 1024 }, {
                ~gaiaAudioTarget.sendMsg('/gaia/audio', ~gaiaAudioToken,
                    sequence, s.sampleRate.asInteger, *msg[4..]);
            });
        });
    }, '/b_setn', s.addr);
    // A crashed web process cannot leave the tap running indefinitely.
    Routine({ loop {
        1.wait;
        if(~gaiaAudioToken.notNil and: { (Main.elapsedTime - ~gaiaAudioLease) > 6 }, {
            ~gaiaAudioStop.value;
        });
    } }).play(SystemClock);

    OSCdef(\gaiaVolumes, { |msg|
        [\background, \event_1, \event_2, \event_3].do({ |channel, index|
            ~gaiaVolumeGroups[channel].set(\volumeGain, msg[index + 1].asFloat.clip(0, 1));
        });
    }, '/gaia/volumes', recvPort: oscPort);
    OSCdef(\earthCue, {
        |msg, time, addr, recvPort|
        var eventId = msg[1];
        var kind = msg[2].asString;
        var instrument = msg[3].asString;
        var pitch = msg[4].asFloat;
        var velocity = msg[5].asFloat;
        var duration = msg[6].asFloat;
        var pan = msg[7].asFloat;
        var strength = msg[8].asFloat;
        var longitude = msg[9].asFloat;
        var latitude = msg[10].asFloat;
        var magnitude = msg[11].asFloat;
        var depth = msg[12].asFloat;
        var synthName = \earthquake;
        var volumeGain = if(msg.size > 13, { msg[13].asFloat.clip(0, 1) }, { 1 });
        var channel = if(msg.size > 14, { msg[14].asString.asSymbol }, { \preview });
        var group = ~gaiaVolumeGroups[channel] ? ~gaiaVolumeGroups[\preview];

        if(instrument == "seismic_bells", { synthName = \seismicBells });
        if(instrument == "volcanic_eruption", { synthName = \volcanicEruption });
        if(instrument == "lightning_glass", { synthName = \lightningGlass });
        if(instrument == "natural_thunder", { synthName = \naturalThunder });
        if(instrument == "test_tone", { synthName = \testTone });
        if(instrument == "tectonic_drone", { synthName = \tectonicDrone });
        if(instrument == "ocean_swell", { synthName = \oceanSwell });
        if(instrument == "tidal_bell", { synthName = \tidalBell });
        if(instrument == "storm_potential", { synthName = \stormPotential });
        Synth(synthName, [
            \out, ~gaiaMixBus,
            \freq, pitch.midicps,
            \amp, velocity.linlin(20, 127, 0.08, 0.58),
            \duration, duration,
            \pan, pan,
            \depth, depth,
            \strength, strength,
            \volumeGain, volumeGain
        ], group);
        if(kind != "lightning_flash", {
            ("Gaia cue " ++ eventId ++ " -> " ++ instrument ++ " M" ++ magnitude.round(0.1)
                ++ " @ " ++ latitude.round(0.01) ++ ", "
                ++ longitude.round(0.01)).postln;
        });
    }, '/gaia/cue', recvPort: oscPort);

    OSCdef(\gaiaLayer, {
        |msg, time, addr, recvPort|
        var eventId = msg[1];
        var kind = msg[2].asString;
        var instrument = msg[3].asString;
        var pitch = msg[4].asFloat;
        var velocity = msg[5].asFloat;
        var transition = msg[6].asFloat;
        var pan = msg[7].asFloat;
        var strength = msg[8].asFloat;
        var depth = msg[12].asFloat;
        var key = kind.asSymbol;
        var layer = ~gaiaLayers[key];
        var synthName;
        var volumeGain = if(msg.size > 13, { msg[13].asFloat.clip(0, 1) }, { 1 });

        if(instrument == "ocean_swell", { synthName = \oceanSwellLayer });
        if(instrument == "storm_potential", { synthName = \stormRainLayer });
        if(synthName.notNil, {
            if(layer.isNil, {
                layer = Synth(synthName, [
                    \out, ~gaiaMixBus,
                    \freq, pitch.midicps,
                    \amp, velocity.linlin(20, 127, 0.06, 0.34),
                    \transition, transition,
                    \pan, pan,
                    \depth, depth,
                    \strength, strength,
                    \volumeGain, volumeGain
                ], ~gaiaVolumeGroups[\background]);
                ~gaiaLayers[key] = layer;
            }, {
                layer.set(
                    \freq, pitch.midicps,
                    \amp, velocity.linlin(20, 127, 0.06, 0.34),
                    \transition, transition,
                    \pan, pan,
                    \depth, depth,
                    \strength, strength,
                    \volumeGain, volumeGain
                );
            });
            ("Gaia layer " ++ kind ++ " updated from " ++ eventId).postln;
        });
    }, '/gaia/layer', recvPort: oscPort);

    OSCdef(\gaiaLayerStop, {
        |msg, time, addr, recvPort|
        var key = msg[1].asString.asSymbol;
        var release = msg[2].asFloat;
        var layer = ~gaiaLayers.removeAt(key);
        if(layer.notNil, { layer.set(\release, release, \gate, 0) });
        ("Gaia layer " ++ key ++ " released").postln;
    }, '/gaia/layer/stop', recvPort: oscPort);

    ("Gaiascapes listening for OSC on UDP " ++ oscPort).postln;
});
)
