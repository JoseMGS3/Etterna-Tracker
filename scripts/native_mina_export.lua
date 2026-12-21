-- Temporary, explicitly installed diagnostic actor. Only reads loaded songs.
-- Filled by native_mina_export.py; not a standalone theme script.
local cases = __CASES__
local destination = __DESTINATION__
local token = __TOKEN__
local function hex(s)
    return (tostring(s):gsub(".", function(c) return string.format("%02x", string.byte(c)) end))
end
local function num(x)
    assert(type(x) == "number" and x == x and math.abs(x) < math.huge, "invalid number")
    return string.format("%.17g", x)
end
local skills = {"Overall","Stream","Jumpstream","Handstream","Stamina","JackSpeed","Chordjack","Technical"}
local function rating_snapshot()
    -- GetWifeScore returns SSRNormPercent only with this preference.
    -- Never change preferences from an audit.
    assert(PREFSMAN:GetPreference("SortBySSRNormPercent") == true, "Enable SortBySSRNormPercent for rating audit")
    SCOREMAN:SortSSRs("Skillset_Overall")
    local pb, charts, count = {}, {}, 0
    local total_pb, loaded_pb, single_pb = 0, 0, 0
    for i = 1, 200001 do
        local hs = SCOREMAN:GetTopSSRHighScore(i, "Skillset_Overall")
        if not hs then break end
        assert(i <= 200000, "PB inventory limit")
        total_pb = total_pb + 1
        local key = hs:GetChartKey()
        local st = SONGMAN:GetStepsByChartKey(key)
        if st then loaded_pb = loaded_pb + 1 end
        -- EnumHelper::LuaXType prefixes StepsTypeToString, whose words
        -- are capitalized: StepsType_Dance_Single, not the C++ enum name.
        if st and st:GetStepsType() == "StepsType_Dance_Single" then
            single_pb = single_pb + 1
            local id = hs:GetScoreKey()
            assert(not pb[id], "Duplicate PB")
            pb[id] = true
            charts[key] = true
        end
    end
    local records, seen = {}, {}
    for key in pairs(charts) do
        local rates = assert(SCOREMAN:GetScoresByKey(key), "No score groups")
        for _, group in pairs(rates) do
            for _, hs in ipairs(group:GetScores()) do
                local id = hs:GetScoreKey()
                assert(hs:GetChartKey() == key and not seen[id], "Score inventory mismatch")
                seen[id] = true
                count = count + 1
                assert(count <= 200000, "Score inventory limit")
                local record = {"Q",hex(id),hex(key),num(hs:GetMusicRate()),num(hs:GetWifeScore()),
                    num(hs:GetSSRCalcVersion()),hs:GetEtternaValid() and "1" or "0",
                    hs:GetChordCohesion() and "0" or "1",hs:GetGrade()=="Grade_Failed" and "1" or "0",
                    pb[id] and "1" or "0"}
                for _, skill in ipairs(skills) do record[#record+1] = num(hs:GetSkillsetSSR("Skillset_"..skill)) end
                records[#records+1] = table.concat(record,"\t")
            end
        end
    end
    for id in pairs(pb) do assert(seen[id],"Missing PB (possibly colliding display rate)") end
    assert(count > 0, string.format("No loaded 4K scores (PB total=%d, loaded=%d, dance-single=%d)", total_pb, loaded_pb, single_pb))
    return "B\tok\t"..tostring(count).."\n"..table.concat(records,"\n")
end
local previous = nil
local function export(c)
    local st = assert(SONGMAN:GetStepsByChartKey(c.key), "chart not loaded")
    assert(st:GetChartKey() == c.key and st:GetNumColumns() == 4, "chart identity")
    local filename = st:GetFilename()
    local lines = {"C\t"..c.id.."\t"..c.key.."\t"..hex(filename)}
    local reuse = previous and previous.key == c.key and previous.filename == filename
    if reuse then
        lines[#lines+1] = "G\t"..previous.id
    else
        local nd = st:GetNonEmptyNoteData()
        local times = st:GetETANER()
        assert(type(nd) == "table" and type(times) == "table" and #times > 0 and #times == #nd[1], "row data mismatch")
        for i = 1, #times do
        assert(times[i].row == nd[1][i], "native row identity mismatch")
        local mask = 0
        for lane = 1, 4 do
            assert(#nd[lane+1] == #times, "column length mismatch")
            local ty = nd[lane+1][i]
            -- GetNonEmptyNoteData maps Tap=1 and HoldHead=2. IsNote()
            -- includes exactly those two; all other events are excluded.
            if ty == 1 or ty == 2 then mask = mask + 2^(lane-1) end
        end
        -- Keep non-note rows as mask 0: etaner[0] can be a mine.
        lines[#lines+1] = "R\t"..num(times[i].row).."\t"..num(mask).."\t"..num(times[i].time)
        end
    end
    if c.msd then
        local msd = {"M"}
        for skill = 1, 8 do msd[#msd+1] = num(st:GetMSD(c.rate, skill)) end
        lines[#lines+1] = table.concat(msd, "\t")
    end
    local ssr = st:GetSSRs(c.rate, c.goal)
    assert(type(ssr) == "table" and #ssr == 8, "SSR unavailable")
    local scores = {"S"}
    for i = 1, 8 do scores[#scores+1] = num(ssr[i]) end
    lines[#lines+1] = table.concat(scores, "\t")
    if not reuse then previous = {key=c.key,filename=filename,id=c.id} end
    return table.concat(lines, "\n")
end
local lines = {"MINA527\t"..token}
local i = 1
local running = false
return Def.ActorFrame {
    OnCommand=function(self)
        -- Song selection has the active profile. Defer the rating-only
        -- capture until its screen actors have initialized.
        self:sleep(#cases == 0 and 1.0 or 0.0):queuecommand("BeginExport")
    end,
    BeginExportCommand=function(self)
        if running or FILEMAN:DoesFileExist(destination) then return end
        running = true
        local lifts = PREFSMAN:GetPreference("LiftsOnOsuHolds")
        assert(type(lifts) == "boolean", "LiftsOnOsuHolds preference unavailable")
        lines[#lines+1] = "P\tLiftsOnOsuHolds\t"..(lifts and "1" or "0")
        if #cases == 0 or (cases[1] and cases[1].rating) then
            local ok, record = pcall(function()
                local profile = assert(PROFILEMAN:GetProfile(PLAYER_1), "profile unavailable")
                local a = {"A", hex(profile:GetGUID()), num(profile:GetPlayerRating())}
                for _, skill in ipairs({"Stream","Jumpstream","Handstream","Stamina","JackSpeed","Chordjack","Technical"}) do
                    a[#a+1] = num(profile:GetPlayerSkillsetRating("Skillset_"..skill))
                end
                return table.concat(a, "\t")
            end)
            if ok then
                lines[#lines+1] = record
                local success, snapshot = pcall(rating_snapshot)
                lines[#lines+1] = success and snapshot or ("B\tunavailable\t"..hex(snapshot))
            else
                lines[#lines+1] = "B\tunavailable\t"..hex(record)
            end
        end
        SCREENMAN:SystemMessage("MinaCalc diagnostic started: "..tostring(#cases).." scenarios")
        self:sleep(0.5):queuecommand("ExportNext")
    end,
    ExportNextCommand=function(self)
        if i > #cases then
            lines[#lines+1] = "END\t"..tostring(#cases)
            local ok = File.Write(destination, table.concat(lines, "\n").."\n")
            if ok then SCREENMAN:SystemMessage("MinaCalc diagnostic exported: "..destination)
            else SCREENMAN:SystemMessage("MinaCalc diagnostic could not write output") end
            return
        end
        local c = cases[i]
        local ok, result = pcall(export,c)
        if ok then lines[#lines+1] = result
        else lines[#lines+1] = "E\t"..c.id.."\t"..hex(result) end
        if i % 200 == 0 then SCREENMAN:SystemMessage("MinaCalc diagnostic: "..tostring(i).."/"..tostring(#cases)) end
        i = i + 1
        self:sleep(0.01):queuecommand("ExportNext")
    end
}
