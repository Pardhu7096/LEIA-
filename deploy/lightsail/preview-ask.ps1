# Isolated one-time preview. Run from the checked-out branch in Docker Desktop.
param([switch]$Gemini, [switch]$Consultations)
$prefix = 'leia-ask'
$apiPort = 8100
$webPort = 3100
$aiOptions = @('-e', 'LEIA_AI_ENABLED=false')
if ($Gemini) {
    $prefix = 'leia-gemini'
    $apiPort = 8200
    $webPort = 3200
    $aiOptions = @('-e', 'GEMINI_API_KEY', '-e', 'LEIA_AI_PROVIDER=gemini',
        '-e', 'LEIA_GUEST_AI_ENABLED=true', '-e', 'LEIA_AI_ENABLED=true',
        '-e', 'LEIA_AI_MAX_ATTEMPTS=1', '-e', 'LEIA_AI_GLOBAL_PER_DAY=20',
        '-e', 'LEIA_AI_DAILY_BUDGET_INR=5')
}
$consultOptions = @('-e', 'LEIA_PUBLIC_CONSULTATIONS_ENABLED=false')
if ($Consultations) {
    $prefix = 'leia-leads'
    $apiPort = 8300
    $webPort = 3300
    $relay = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
    $consultOptions = @('-e', 'LEIA_PUBLIC_CONSULTATIONS_ENABLED=true', '-e', "LEIA_ENQUIRY_RELAY_SECRET=$relay")
}
$ErrorActionPreference = 'Stop'
$webOptions = $consultOptions
if ($Consultations) { $webOptions += @('-e','LEIA_ENQUIRY_LOCAL_PREVIEW=1') }
function Invoke-PreviewDocker {
    & docker @args
    if ($LASTEXITCODE -ne 0) { throw "Preview Docker step failed: $($args[0])" }
}
function Wait-PreviewUrl([string]$Url) {
    for ($i=0; $i -lt 60; $i++) {
        try {
            $null = Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 3
            return
        } catch { Start-Sleep -Seconds 1 }
    }
    throw "Preview did not start at $Url"
}
Push-Location "$PSScriptRoot/../.."
try {
    if ((Invoke-PreviewDocker context show) -ne 'desktop-linux') { throw 'Select Docker Desktop Linux first.' }
    $sha = git rev-parse HEAD
    if ($LASTEXITCODE -ne 0) { throw 'Run from a git worktree.' }
    $api = "${prefix}-api:$sha"
    $web = "${prefix}-web:$sha"
    $network = "${prefix}-preview"
    if ((Invoke-PreviewDocker network ls --format '{{.Name}}') -contains $network) {
        throw "Preview network already exists. Check docker ps -a --filter name=$prefix before retrying."
    }
    Invoke-PreviewDocker build --platform linux/amd64 -f deploy/lightsail/api.Dockerfile --build-arg EXPO_PUBLIC_API_URL=http://127.0.0.1:$apiPort -t $api .
    Invoke-PreviewDocker build --platform linux/amd64 -f deploy/lightsail/web.Dockerfile -t $web .
    $dbPass = [guid]::NewGuid().ToString('N')
    $appPass = [guid]::NewGuid().ToString('N')
    $jwt = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
    if ($Gemini -and !$env:GEMINI_API_KEY) {
        $key = Read-Host 'Gemini API key for local synthetic searches only' -AsSecureString
        if (!$key.Length) { throw 'Missing Gemini key' }
    }
    if ($Consultations) {
        $agentKey = Read-Host 'Choose a temporary preview agent password (12-128 ASCII characters)' -AsSecureString
        $agentPass = [System.Net.NetworkCredential]::new('', $agentKey).Password
        if ($agentPass -cnotmatch '^[ -~]{12,128}$') { throw 'Use 12-128 printable ASCII characters.' }
        $agentHash = $agentPass | docker run --rm -i $api python -c "import sys; from pwdlib import PasswordHash; print(PasswordHash.recommended().hash(sys.stdin.readline().rstrip(chr(13)+chr(10))))"
        if ($LASTEXITCODE -ne 0 -or $agentHash -notlike '$argon2*') { throw 'Could not prepare preview login.' }
    }
    Invoke-PreviewDocker network create $network
    Invoke-PreviewDocker run -d --network $network --name ${prefix}-db -e POSTGRES_DB=leia -e "POSTGRES_PASSWORD=$dbPass" postgres:16-bookworm
    for ($i=0; $i -lt 60; $i++) {
        docker exec ${prefix}-db pg_isready -q -h 127.0.0.1 -U postgres -d leia
        if ($LASTEXITCODE -eq 0) { break }
        Start-Sleep -Seconds 1
    }
    if ($i -eq 60) { throw 'Preview database did not start.' }
    Invoke-PreviewDocker exec ${prefix}-db psql -U postgres -d leia -v ON_ERROR_STOP=1 -c "CREATE ROLE leia_app LOGIN PASSWORD '$appPass' NOSUPERUSER NOCREATEDB NOCREATEROLE"
    Invoke-PreviewDocker run --rm --network $network -e "DATABASE_URL=postgresql://postgres:${dbPass}@${prefix}-db:5432/leia" -e "JWT_SECRET=$jwt" $api python -m migrate_crm
    $seed = @'
WITH agent AS (
  INSERT INTO public.users (id,name,email,password_hash,role)
  VALUES (gen_random_uuid(),'Preview','preview-agent@example.com','disabled','agent') RETURNING id
)
INSERT INTO public.properties (id,created_by,title,property_type,locality,city,price,bedrooms,area_sqft,status,availability)
SELECT gen_random_uuid(),id,'Preview - Pendurthi 2 BHK','flat','Pendurthi','Visakhapatnam',4800000,2,1100,'approved','available' FROM agent;
'@
    if ($Consultations) { $seed = $seed.Replace("'disabled'", "'$agentHash'") }
    Invoke-PreviewDocker exec ${prefix}-db psql -U postgres -d leia -v ON_ERROR_STOP=1 -c $seed
    $previousKey = $env:GEMINI_API_KEY
    try {
        if ($Gemini -and !$previousKey) {
            $env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new('', $key).Password
        }
        Invoke-PreviewDocker run -d --name ${prefix}-api --network $network --network-alias api -p 127.0.0.1:${apiPort}:8000 -e "DATABASE_URL=postgresql://leia_app:${appPass}@${prefix}-db:5432/leia" -e "JWT_SECRET=$jwt" -e GROQ_API_KEY=disabled-local-test @aiOptions -e STUDIO_ALLOW_PAID=0 -e MARKETING_JOBS_ENABLED=false @consultOptions -e "LEIA_AUTH_ORIGINS=http://127.0.0.1:$apiPort,http://127.0.0.1:$webPort" -e LEIA_WEB_ORIGIN=http://127.0.0.1:$webPort $api
    } finally { $env:GEMINI_API_KEY = $previousKey }
    Wait-PreviewUrl "http://127.0.0.1:$apiPort/health"
    $found = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$apiPort/guest-search" -ContentType application/json -Body '{"message":"2 BHK flats in Pendurthi"}'
    if ($found.properties.Count -ne 1) { throw 'Expected one guest result.' }
    $followUp = @{ message = 'Under 30 lakhs'; filters = $found.filters } | ConvertTo-Json -Depth 6
    $below = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$apiPort/guest-search" -ContentType application/json -Body $followUp
    if ($below.properties.Count -ne 0 -or $below.filters.location -ne 'Pendurthi' -or $below.filters.bedrooms -ne 2) { throw 'Guest follow-up failed.' }
    Invoke-PreviewDocker run -d --name ${prefix}-web --network $network -p 127.0.0.1:${webPort}:3000 -e LEIA_API_ORIGIN=http://127.0.0.1:$apiPort -e LEIA_INTERNAL_API_ORIGIN=http://api:8000 -e LEIA_PRIVACY_CONTACT=test@example.com @webOptions $web
    Wait-PreviewUrl "http://127.0.0.1:$webPort/"
    if ($Consultations) {
        $id = $found.properties[0].id
        $listing = "http://127.0.0.1:$webPort/properties/$id"
        $page = Invoke-WebRequest -UseBasicParsing -Uri $listing
        if ($page.Content -notmatch 'id="consultation"') { throw 'Consultation form missing.' }
        Write-Host "Agent CRM: http://127.0.0.1:$apiPort/agent/  preview-agent@example.com"
        Write-Host "Open ${listing}#consultation and send one synthetic request as Preview Buyer with +12025550123."
        $null = Read-Host 'Press Enter after Request received to check the agent inbox'
        $credentials = @{email='preview-agent@example.com'; password=$agentPass} | ConvertTo-Json
        $session = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$apiPort/auth/staff/login" -ContentType application/json -Body $credentials
        $inbox = Invoke-RestMethod -Uri "http://127.0.0.1:$apiPort/staff/properties/$id/enquiries" -Headers @{Authorization="Bearer $($session.access_token)"}
        $matched = @($inbox.enquiries | Where-Object { $_.phone -eq '+12025550123' -and $_.customer_name -eq 'Preview Buyer' })
        if ($matched.Count -ne 1) { throw 'Expected one Preview Buyer request in the listing agent inbox.' }
        Write-Host 'PASS - the listing agent received one Preview Buyer consultation.'
    }
    Write-Host "Preview ready at http://127.0.0.1:$webPort/ - synthetic data only"
} finally { Pop-Location }
